"""Repository adapter for Click 8.5.1 providing Docker Stage C dual-execution."""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from code_factory.config import FactoryPaths
from code_factory.synthesis.models import (
    FeatureTestBundle,
    PytestRunSummary,
    ReferencePatch,
    StageCValidationReport,
    TaskSpecification,
)


class StageCValidationError(RuntimeError):
    """Raised when Docker setup, baseline verification, or Stage C execution fails."""


_JSON_START = "===STAGE_C_JSON_START==="
_JSON_END = "===STAGE_C_JSON_END==="

_STAGE_C_DOCKERFILE = """\
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \\
    PYTHONUNBUFFERED=1

RUN apt-get update \\
    && apt-get install -y --no-install-recommends git less \\
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

RUN pip install --no-cache-dir "flit_core>=3.11,<4" "pytest>=8.0"

WORKDIR /workspace/click
COPY click.tar /tmp/click.tar
RUN tar -xf /tmp/click.tar -C /workspace/click \\
    && rm /tmp/click.tar \\
    && git init -q \\
    && git config user.email "stagec@example.invalid" \\
    && git config user.name "Stage C Verifier" \\
    && git add . \\
    && git commit -q -m "base" \\
    && pip install --no-cache-dir --no-build-isolation --no-deps -e .
"""

_CONTAINER_SCRIPT = '''"""In-container Stage C runner executed inside Linux Docker."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

JSON_START = "===STAGE_C_JSON_START==="
JSON_END = "===STAGE_C_JSON_END==="

_COUNT_PATTERNS = {
    "passed": re.compile(r"(\\d+)\\s+passed\\b"),
    "failed": re.compile(r"(\\d+)\\s+failed\\b"),
    "skipped": re.compile(r"(\\d+)\\s+skipped\\b"),
    "errored": re.compile(r"(\\d+)\\s+errors?\\b"),
    "xfailed": re.compile(r"(\\d+)\\s+xfailed\\b"),
    "deselected": re.compile(r"(\\d+)\\s+deselected\\b"),
}


def _parse_counts(output: str) -> dict[str, int]:
    counts = {key: 0 for key in _COUNT_PATTERNS}
    summary_line = ""
    for line in reversed(output.splitlines()):
        stripped = line.strip()
        if stripped.startswith("=") and (
            "passed" in stripped or "failed" in stripped or "error" in stripped
        ):
            summary_line = stripped
            break
    target = summary_line or output
    for key, pattern in _COUNT_PATTERNS.items():
        match = pattern.search(target)
        if match is not None:
            counts[key] = int(match.group(1))
    return counts


def _run_pytest(args: list[str]) -> dict[str, object]:
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-o",
        "cache_dir=/tmp/pytest_cache",
        "--basetemp=/tmp/pytest_tmp",
        "-rA",
        *args,
    ]
    start = time.monotonic()
    res = subprocess.run(
        cmd,
        cwd="/workspace/click",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    duration = round(time.monotonic() - start, 3)
    combined = (res.stdout or "") + "\\n" + (res.stderr or "")
    counts = _parse_counts(combined)
    tail = "\\n".join(combined.strip().splitlines()[-30:])
    return {
        "command": " ".join(cmd[2:]),
        "exit_code": res.returncode,
        "duration_sec": duration,
        "stdout_tail": tail,
        **counts,
    }


def _collect_nodes(targets: list[str]) -> list[str]:
    res = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-o",
            "cache_dir=/tmp/pytest_cache",
            "--collect-only",
            "-q",
            *targets,
        ],
        cwd="/workspace/click",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Collection failed for {targets}: {res.stdout}\\n{res.stderr}")
    return [
        line.strip()
        for line in res.stdout.splitlines()
        if "::" in line and line.strip().startswith("tests/")
    ]


def main() -> int:
    cfg = json.loads(Path("/tmp/input/config.json").read_text(encoding="utf-8"))
    mode = cfg["mode"]
    repo = Path("/workspace/click")
    test_filename = cfg["test_filename"]
    p2p_files: list[str] = cfg["p2p_files"]
    verify_full_suite: bool = bool(cfg.get("verify_full_suite", False))

    patch_applied = True
    if mode == "patched":
        chk = subprocess.run(
            ["git", "apply", "--check", "/tmp/input/solution.patch"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        if chk.returncode != 0:
            payload = {
                "patch_applies_cleanly": False,
                "error": chk.stderr or chk.stdout,
            }
            print(f"{JSON_START}{json.dumps(payload)}{JSON_END}")
            return 1
        subprocess.run(
            ["git", "apply", "/tmp/input/solution.patch"],
            cwd=repo,
            check=True,
        )

    dest_test = repo / "tests" / test_filename
    shutil.copyfile(f"/tmp/input/{test_filename}", dest_test)

    env_res = subprocess.run(
        [sys.executable, "-W", "error", "-c", "import click; print(click.__file__)"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    if env_res.returncode != 0:
        raise RuntimeError(f"Import check failed under -W error: {env_res.stderr}")

    f2p_rel = f"tests/{test_filename}"
    f2p_nodes = _collect_nodes([f2p_rel])
    p2p_nodes = _collect_nodes(p2p_files)

    p2p_summary = _run_pytest(p2p_files)
    f2p_summary = _run_pytest([f2p_rel])

    full_suite_summary = None
    if mode == "patched" and verify_full_suite:
        full_suite_summary = _run_pytest([f"--ignore={f2p_rel}"])

    os.sync()
    payload = {
        "patch_applies_cleanly": patch_applied,
        "f2p_nodes": f2p_nodes,
        "p2p_nodes": p2p_nodes,
        "p2p_summary": p2p_summary,
        "f2p_summary": f2p_summary,
        "full_suite_summary": full_suite_summary,
    }
    print(f"{JSON_START}{json.dumps(payload)}{JSON_END}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def _run_host_cmd(args: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def default_stage_c_image_tag(base_commit: str) -> str:
    """Return deterministic cached Docker image tag for Click's Stage C sandbox."""
    return f"code-factory-click-stage-c:{base_commit[:12]}"


def check_docker_ready() -> None:
    """Verify Docker daemon is reachable before Stage C execution."""
    res = _run_host_cmd(["docker", "info", "--format", "{{.ServerVersion}}"])
    if res.returncode != 0:
        raise StageCValidationError(
            f"Docker daemon is unavailable for Stage C validation: {res.stderr.strip()}"
        )


def ensure_stage_c_image(
    paths: FactoryPaths,
    base_commit: str,
    *,
    image_tag: str | None = None,
    rebuild: bool = False,
) -> str:
    """Build (or reuse cached) Linux Docker image pre-loaded with Click at base_commit."""
    tag = image_tag or default_stage_c_image_tag(base_commit)
    check_docker_ready()

    if not rebuild:
        inspect = _run_host_cmd(["docker", "image", "inspect", tag])
        if inspect.returncode == 0:
            return tag

    with tempfile.TemporaryDirectory() as tmp_dir:
        build_dir = Path(tmp_dir)
        archive_res = _run_host_cmd(
            [
                "git",
                "-c",
                "core.autocrlf=false",
                "-C",
                str(paths.repo_dir),
                "archive",
                "--format=tar",
                f"--output={build_dir / 'click.tar'}",
                base_commit,
            ]
        )
        if archive_res.returncode != 0:
            raise StageCValidationError(
                f"Failed to export git archive at {base_commit}: {archive_res.stderr.strip()}"
            )

        dockerfile_path = build_dir / "Dockerfile"
        dockerfile_path.write_text(_STAGE_C_DOCKERFILE, encoding="utf-8", newline="\n")

        build_res = _run_host_cmd(["docker", "build", "-t", tag, str(build_dir)])
        if build_res.returncode != 0:
            raise StageCValidationError(
                f"Docker build failed for {tag}:\n{build_res.stdout}\n{build_res.stderr}"
            )

    return tag


def parse_stage_c_container_payload(stdout: str) -> dict[str, Any]:
    """Extract delimited JSON payload printed by /tmp/input/run_stage_c.py."""
    match = re.search(
        re.escape(_JSON_START) + r"(\{.*\})" + re.escape(_JSON_END),
        stdout,
        re.DOTALL,
    )
    if match is None:
        tail = "\n".join(stdout.strip().splitlines()[-30:])
        raise StageCValidationError(
            f"Stage C container did not emit expected JSON delimiter. Output tail:\n{tail}"
        )
    data = json.loads(match.group(1))
    if not isinstance(data, dict):
        raise StageCValidationError("Stage C container payload was not a JSON object.")
    return data


def _summary_from_dict(raw: dict[str, Any]) -> PytestRunSummary:
    return PytestRunSummary(
        command=str(raw["command"]),
        exit_code=int(raw["exit_code"]),
        passed=int(raw.get("passed", 0)),
        failed=int(raw.get("failed", 0)),
        skipped=int(raw.get("skipped", 0)),
        errored=int(raw.get("errored", 0)),
        xfailed=int(raw.get("xfailed", 0)),
        deselected=int(raw.get("deselected", 0)),
        duration_sec=float(raw.get("duration_sec", 0.0)),
        stdout_tail=str(raw.get("stdout_tail", "")),
    )


def _run_container_phase(
    *,
    image_tag: str,
    mode: str,
    patch_text: str,
    test_bundle: FeatureTestBundle,
    verify_full_suite: bool,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp_dir:
        mount_dir = Path(tmp_dir).resolve()
        (mount_dir / "solution.patch").write_text(
            patch_text, encoding="utf-8", newline="\n"
        )
        (mount_dir / test_bundle.test_filename).write_text(
            test_bundle.test_source, encoding="utf-8", newline="\n"
        )
        (mount_dir / "run_stage_c.py").write_text(
            _CONTAINER_SCRIPT, encoding="utf-8", newline="\n"
        )
        cfg = {
            "mode": mode,
            "test_filename": test_bundle.test_filename,
            "p2p_files": test_bundle.relevant_pass_to_pass_files,
            "verify_full_suite": verify_full_suite,
        }
        (mount_dir / "config.json").write_text(
            json.dumps(cfg), encoding="utf-8", newline="\n"
        )

        res = _run_host_cmd(
            [
                "docker",
                "run",
                "--rm",
                "--network=none",
                "-v",
                f"{mount_dir}:/tmp/input:ro",
                image_tag,
                "python",
                "/tmp/input/run_stage_c.py",
            ]
        )
        if _JSON_START not in res.stdout:
            raise StageCValidationError(
                f"Docker {mode} container exited {res.returncode} cleanly without payload:\n"
                f"{res.stdout}\n{res.stderr}"
            )
        return parse_stage_c_container_payload(res.stdout)


def _evaluate_stage_c_notes(
    *,
    baseline_p2p: PytestRunSummary,
    baseline_f2p: PytestRunSummary,
    patched_p2p: PytestRunSummary,
    patched_f2p: PytestRunSummary,
    f2p_total: int,
    full_raw: object,
) -> tuple[bool, list[str]]:
    notes: list[str] = []
    passed = True
    if baseline_p2p.exit_code != 0 or baseline_p2p.failed != 0 or baseline_p2p.errored != 0:
        passed = False
        notes.append(
            f"Baseline pass_to_pass failed (exit={baseline_p2p.exit_code}, "
            f"failed={baseline_p2p.failed}, errored={baseline_p2p.errored})."
        )
    if baseline_f2p.passed != 0 or (baseline_f2p.failed + baseline_f2p.errored) != f2p_total:
        passed = False
        notes.append(
            f"Baseline fail_to_pass did not fail 100% of collected feature tests "
            f"(passed={baseline_f2p.passed}, failed={baseline_f2p.failed}, "
            f"errored={baseline_f2p.errored}, collected={f2p_total})."
        )
    if patched_p2p.exit_code != 0 or patched_p2p.failed != 0 or patched_p2p.errored != 0:
        passed = False
        notes.append(
            f"Patched pass_to_pass regressed (exit={patched_p2p.exit_code}, "
            f"failed={patched_p2p.failed}, errored={patched_p2p.errored})."
        )
    if (
        patched_f2p.exit_code != 0
        or patched_f2p.passed != f2p_total
        or patched_f2p.failed != 0
        or patched_f2p.skipped != 0
    ):
        passed = False
        notes.append(
            f"Patched fail_to_pass did not pass 100% cleanly "
            f"(exit={patched_f2p.exit_code}, passed={patched_f2p.passed}/{f2p_total})."
        )
    if isinstance(full_raw, dict):
        full_summary = _summary_from_dict(full_raw)
        notes.append(
            "Patched full Click default suite: "
            f"exit={full_summary.exit_code}, passed={full_summary.passed}, "
            f"failed={full_summary.failed}, skipped={full_summary.skipped}, "
            f"deselected={full_summary.deselected}, xfailed={full_summary.xfailed}, "
            f"duration={full_summary.duration_sec}s."
        )
        if full_summary.exit_code != 0 or full_summary.failed != 0 or full_summary.errored != 0:
            passed = False
            notes.append("Patched full Click default suite reported regressions.")
    return passed, notes


def run_stage_c_dual_execution(
    spec: TaskSpecification,
    patch: ReferencePatch,
    test_bundle: FeatureTestBundle,
    paths: FactoryPaths,
    *,
    image_tag: str | None = None,
    verify_full_suite: bool = True,
) -> tuple[StageCValidationReport, list[str], list[str]]:
    """Run baseline-vs-patched Docker verification and return Stage C report + node IDs."""
    resolved_tag = ensure_stage_c_image(paths, spec.base_commit, image_tag=image_tag)
    baseline_payload = _run_container_phase(
        image_tag=resolved_tag,
        mode="baseline",
        patch_text=patch.patch_text,
        test_bundle=test_bundle,
        verify_full_suite=False,
    )
    patched_payload = _run_container_phase(
        image_tag=resolved_tag,
        mode="patched",
        patch_text=patch.patch_text,
        test_bundle=test_bundle,
        verify_full_suite=verify_full_suite,
    )
    patch_applies_cleanly = bool(patched_payload.get("patch_applies_cleanly", False))
    if not patch_applies_cleanly:
        raise StageCValidationError(
            f"Solution patch failed to apply inside Docker for {spec.slug!r}: "
            f"{patched_payload.get('error', 'unknown error')}"
        )

    baseline_p2p = _summary_from_dict(baseline_payload["p2p_summary"])
    baseline_f2p = _summary_from_dict(baseline_payload["f2p_summary"])
    patched_p2p = _summary_from_dict(patched_payload["p2p_summary"])
    patched_f2p = _summary_from_dict(patched_payload["f2p_summary"])
    f2p_nodes = [str(n) for n in patched_payload.get("f2p_nodes", [])]
    p2p_nodes = [str(n) for n in patched_payload.get("p2p_nodes", [])]

    passed, notes = _evaluate_stage_c_notes(
        baseline_p2p=baseline_p2p,
        baseline_f2p=baseline_f2p,
        patched_p2p=patched_p2p,
        patched_f2p=patched_f2p,
        f2p_total=len(f2p_nodes),
        full_raw=patched_payload.get("full_suite_summary"),
    )
    report = StageCValidationReport(
        slug=spec.slug,
        base_commit=spec.base_commit,
        execution_environment=f"docker:{resolved_tag} (python:3.12-slim linux)",
        patch_applies_cleanly=patch_applies_cleanly,
        baseline_p2p=baseline_p2p,
        baseline_f2p=baseline_f2p,
        patched_p2p=patched_p2p,
        patched_f2p=patched_f2p,
        passed=passed,
        notes=notes,
    )
    return report, f2p_nodes, p2p_nodes


class ClickRepositoryAdapter:
    """Layer B RepositoryAdapter encapsulating Click-specific analysis and Docker validation."""

    adapter_id = "pallets-click"

    def analyze_repository(
        self,
        paths: FactoryPaths,
        policy: object,
        *,
        collect_nodes: bool = True,
    ) -> Any:
        from code_factory.analyzer.repo_analyzer import analyze_repository
        from code_factory.analyzer.test_analyzer import analyze_test_suite
        from code_factory.config import TargetRepoPolicy

        active_policy = policy if isinstance(policy, TargetRepoPolicy) else TargetRepoPolicy()
        test_inventory = analyze_test_suite(paths, collect_nodes=collect_nodes)
        return analyze_repository(paths, active_policy, test_inventory)

    def discover_candidates(self, profile: Any, repo_dir: Path) -> list[Any]:
        from code_factory.adapters.click_candidates import discover_click_candidates

        return discover_click_candidates(profile, repo_dir)

    def mandatory_regression_files(self) -> tuple[str, ...]:
        return ("tests/test_imports.py", "tests/test_info_dict.py")

    def run_sandbox_verification(
        self,
        spec: TaskSpecification,
        patch: ReferencePatch,
        tests_bundle: FeatureTestBundle,
        paths: FactoryPaths,
        *,
        verify_full_suite: bool = True,
    ) -> tuple[StageCValidationReport, list[str], list[str]]:
        return run_stage_c_dual_execution(
            spec, patch, tests_bundle, paths, verify_full_suite=verify_full_suite
        )


def collect_linux_passing_p2p_by_file(
    paths: FactoryPaths,
    base_commit: str,
    test_files: list[str],
    *,
    image_tag: str | None = None,
) -> dict[str, list[str]]:
    """Run baseline Click tests inside Linux Docker and return non-skipped passing IDs per file."""
    resolved_tag = ensure_stage_c_image(paths, base_commit, image_tag=image_tag)
    unique_files = sorted(set(test_files))
    res = _run_host_cmd(
        [
            "docker",
            "run",
            "--rm",
            "--network=none",
            resolved_tag,
            "pytest",
            "-o",
            "cache_dir=/tmp/pytest_cache",
            "--basetemp=/tmp/pytest_tmp",
            "-rA",
            *unique_files,
        ]
    )
    if res.returncode != 0:
        raise StageCValidationError(
            f"Baseline Linux regression collection failed (exit {res.returncode}):\n"
            f"{res.stdout}\n{res.stderr}"
        )

    by_file: dict[str, list[str]] = {f: [] for f in unique_files}
    for line in res.stdout.splitlines():
        stripped = line.strip()
        if not stripped.startswith("PASSED "):
            continue
        node_id = stripped[7:].strip()
        file_part = node_id.split("::", 1)[0]
        if file_part in by_file:
            by_file[file_part].append(node_id)
    return by_file
