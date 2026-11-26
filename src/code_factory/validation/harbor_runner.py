"""Sequential Harbor 0.25.0 CLI runner (`nop` and `oracle`) and result parser."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal

from harbor.models.trial.result import TrialResult

from code_factory.validation.models import HarborRunAttempt


def find_harbor_executable() -> str:
    """Locate the installed Harbor CLI binary cleanly inside the active Python env."""
    candidate = Path(sys.executable).parent / (
        "harbor.exe" if os.name == "nt" else "harbor"
    )
    if candidate.is_file():
        return str(candidate)
    which_harbor = shutil.which("harbor")
    if which_harbor:
        return which_harbor
    raise FileNotFoundError("Could not locate `harbor` CLI executable.")


def get_harbor_version() -> str:
    """Return `harbor --version` string reported by the installed CLI."""
    cli = find_harbor_executable()
    res = subprocess.run(
        [cli, "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return (res.stdout or res.stderr).strip()


def _latest_trial_dir(output_dir: Path) -> Path | None:
    """Find the most recent Harbor trial directory under a job output root."""
    if not output_dir.is_dir():
        return None
    candidates: list[Path] = []
    for path in output_dir.rglob("result.json"):
        # Trial result sits inside <job_dir>/<trial_name>/result.json (verifier sibling dir).
        parent = path.parent
        if (parent / "verifier").is_dir() or (parent / "agent").is_dir():
            candidates.append(parent)
    if not candidates:
        return None
    candidates.sort(key=lambda p: p.stat().st_mtime)
    return candidates[-1]


def _extract_reward_value(trial: TrialResult) -> float | None:
    if trial.verifier_result is None or trial.verifier_result.rewards is None:
        return None
    rewards = trial.verifier_result.rewards
    if "reward" in rewards:
        return float(rewards["reward"])
    if len(rewards) == 1:
        return float(next(iter(rewards.values())))
    return None


def parse_harbor_run_artifacts(
    *,
    slug: str,
    mode: Literal["nop", "oracle"],
    command: str,
    output_dir: Path,
    harbor_exit_code: int,
    stdout_text: str = "",
    stderr_text: str = "",
) -> HarborRunAttempt:
    """Parse Harbor job/trial outputs and evaluate strict NOP/Oracle pass criteria."""
    expected_reward = 0.0 if mode == "nop" else 1.0
    notes: list[str] = []

    trial_dir = _latest_trial_dir(output_dir)
    if trial_dir is None:
        tail = "\n".join(((stdout_text or "") + "\n" + (stderr_text or "")).splitlines()[-25:])
        notes.append(f"No Harbor trial result directory found under {output_dir}.")
        if tail:
            notes.append(f"CLI output tail:\n{tail}")
        return HarborRunAttempt(
            slug=slug,
            mode=mode,
            command=command,
            output_dir=str(output_dir),
            harbor_exit_code=harbor_exit_code,
            expected_reward=expected_reward,
            passed=False,
            notes=notes,
        )

    job_result_path = trial_dir.parent / "result.json"
    trial_result_path = trial_dir / "result.json"
    verifier_dir = trial_dir / "verifier"
    agent_dir = trial_dir / "agent"
    reward_file_path = verifier_dir / "reward.txt"
    breakdown_path = verifier_dir / "test_breakdown.json"

    trial = TrialResult.model_validate_json(trial_result_path.read_text(encoding="utf-8"))
    actual_reward = _extract_reward_value(trial)
    exception_type = trial.exception_info.exception_type if trial.exception_info else None
    exception_msg = trial.exception_info.exception_message if trial.exception_info else None

    upstream_ok = False
    p2p_total = p2p_passed = p2p_failed = p2p_skipped = p2p_missing = 0
    f2p_total = f2p_passed = f2p_failed = f2p_skipped = f2p_missing = 0

    if breakdown_path.is_file():
        bd: dict[str, Any] = json.loads(breakdown_path.read_text(encoding="utf-8"))
        upstream_ok = bool(bd.get("upstream_integrity_ok", False))
        p2p_total = int(bd.get("pass_to_pass_total", 0))
        p2p_passed = int(bd.get("pass_to_pass_passed", 0))
        p2p_failed = int(bd.get("pass_to_pass_failed", 0))
        p2p_skipped = int(bd.get("pass_to_pass_skipped", 0))
        p2p_missing = int(bd.get("pass_to_pass_missing", 0))
        f2p_total = int(bd.get("fail_to_pass_total", 0))
        f2p_passed = int(bd.get("fail_to_pass_passed", 0))
        f2p_failed = int(bd.get("fail_to_pass_failed", 0))
        f2p_skipped = int(bd.get("fail_to_pass_skipped", 0))
        f2p_missing = int(bd.get("fail_to_pass_missing", 0))
    else:
        notes.append(f"Missing verifier breakdown file at {breakdown_path}.")

    agent_exit_file = agent_dir / "exit-code.txt"
    if mode == "oracle" and agent_exit_file.is_file():
        notes.append(
            f"OracleAgent recorded non-zero exit code: {agent_exit_file.read_text().strip()}."
        )

    passed = True
    if harbor_exit_code != 0:
        passed = False
        notes.append(f"Harbor CLI exited non-zero: {harbor_exit_code}.")
    if exception_type is not None:
        passed = False
        notes.append(f"Trial recorded exception {exception_type}: {exception_msg}")
    if actual_reward is None:
        passed = False
        notes.append("Trial reward is null/missing.")
    elif actual_reward != expected_reward:
        passed = False
        notes.append(
            f"Expected reward {expected_reward}, got {actual_reward}."
        )
    if not upstream_ok:
        passed = False
        notes.append("Upstream Click tests checksum verification failed.")
    if p2p_total <= 0 or p2p_passed != p2p_total or p2p_failed != 0 or p2p_missing != 0:
        passed = False
        notes.append(
            f"Regression tests did not pass cleanly: "
            f"{p2p_passed}/{p2p_total} passed, failed={p2p_failed}, "
            f"skipped={p2p_skipped}, missing={p2p_missing}."
        )
    if f2p_total <= 0:
        passed = False
        notes.append("No fail_to_pass tests recorded in breakdown.")
    elif mode == "nop":
        if f2p_passed != 0 or f2p_failed != f2p_total or f2p_missing != 0 or f2p_skipped != 0:
            passed = False
            notes.append(
                f"NOP baseline must fail all feature tests: "
                f"passed={f2p_passed}, failed={f2p_failed}, skipped={f2p_skipped}, "
                f"missing={f2p_missing} (total={f2p_total})."
            )
    elif (
        f2p_passed != f2p_total
        or f2p_failed != 0
        or f2p_missing != 0
        or f2p_skipped != 0
    ):
        passed = False
        notes.append(
            f"Oracle validation must pass all feature tests: "
            f"passed={f2p_passed}/{f2p_total}, failed={f2p_failed}, "
            f"skipped={f2p_skipped}, missing={f2p_missing}."
        )
    if mode == "oracle" and agent_exit_file.is_file():
        passed = False

    return HarborRunAttempt(
        slug=slug,
        mode=mode,
        command=command,
        output_dir=str(output_dir),
        harbor_exit_code=harbor_exit_code,
        expected_reward=expected_reward,
        actual_reward=actual_reward,
        exception_type=exception_type,
        exception_message=exception_msg,
        upstream_integrity_ok=upstream_ok,
        p2p_total=p2p_total,
        p2p_passed=p2p_passed,
        p2p_failed=p2p_failed,
        p2p_skipped=p2p_skipped,
        p2p_missing=p2p_missing,
        f2p_total=f2p_total,
        f2p_passed=f2p_passed,
        f2p_failed=f2p_failed,
        f2p_skipped=f2p_skipped,
        f2p_missing=f2p_missing,
        job_result_path=str(job_result_path) if job_result_path.is_file() else None,
        trial_result_path=str(trial_result_path),
        test_breakdown_path=str(breakdown_path) if breakdown_path.is_file() else None,
        reward_file_path=str(reward_file_path) if reward_file_path.is_file() else None,
        verifier_dir=str(verifier_dir),
        agent_dir=str(agent_dir),
        passed=passed,
        notes=notes,
    )


def execute_harbor_run(
    *,
    task_dir: Path,
    slug: str,
    mode: Literal["nop", "oracle"],
    output_dir: Path,
) -> HarborRunAttempt:
    """Invoke `harbor run` sequentially against task_dir and parse verified evidence."""
    cli = find_harbor_executable()
    output_dir.mkdir(parents=True, exist_ok=True)
    cmd_args = [
        cli,
        "run",
        "-p",
        str(task_dir),
        "-a",
        mode,
        "-k",
        "1",
        "-o",
        str(output_dir),
        "--no-delete",
        "-y",
    ]
    display_cmd = (
        f"harbor run -p {shlex.quote(str(task_dir))} -a {mode} -k 1 "
        f"-o {shlex.quote(str(output_dir))} --no-delete -y"
    )
    res = subprocess.run(
        cmd_args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    (output_dir / "harbor_cli_stdout.log").write_text(
        res.stdout or "", encoding="utf-8", newline="\n"
    )
    (output_dir / "harbor_cli_stderr.log").write_text(
        res.stderr or "", encoding="utf-8", newline="\n"
    )
    return parse_harbor_run_artifacts(
        slug=slug,
        mode=mode,
        command=display_cmd,
        output_dir=output_dir,
        harbor_exit_code=res.returncode,
        stdout_text=res.stdout or "",
        stderr_text=res.stderr or "",
    )
