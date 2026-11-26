"""Unit tests for Phase 5 Harbor runner parsing, grading enforcement, and evidence reports."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from harbor.models.agent.context import AgentContext
from harbor.models.task.id import LocalTaskId
from harbor.models.trial.config import TrialConfig
from harbor.models.trial.result import AgentInfo, ExceptionInfo, TrialResult
from harbor.models.verifier.result import VerifierResult

from code_factory.config import DEFAULT_BASE_COMMIT
from code_factory.phase5_runner import _run_or_reuse_mode
from code_factory.validation.evidence import render_phase5_markdown, write_phase5_evidence
from code_factory.validation.harbor_runner import parse_harbor_run_artifacts
from code_factory.validation.models import HarborRunAttempt, Phase5ReportData, Phase5TaskSummary


def _write_fake_trial(
    run_root: Path,
    *,
    slug: str,
    reward_map: dict[str, float | int] | None,
    breakdown: dict[str, object] | None,
    exception_info: ExceptionInfo | None = None,
    agent_exit_code: str | None = None,
) -> Path:
    trial_dir = run_root / "job_001" / f"{slug}__abc123"
    (trial_dir / "verifier").mkdir(parents=True)
    (trial_dir / "agent").mkdir(parents=True)

    trial = TrialResult(
        task_name=f"code-factory/click-{slug}",
        trial_name=f"{slug}__abc123",
        trial_uri=trial_dir.as_uri(),
        task_id=LocalTaskId(path=Path(f"output/tasks/{slug}")),
        task_checksum="deadbeef",
        config=TrialConfig(task={"path": Path(f"output/tasks/{slug}")}),
        agent_info=AgentInfo(name="nop", version="1.0.0"),
        agent_result=AgentContext(),
        verifier_result=(
            VerifierResult(rewards=reward_map) if reward_map is not None else None
        ),
        exception_info=exception_info,
    )
    (trial_dir.parent / "result.json").write_text("{}", encoding="utf-8")
    (trial_dir / "result.json").write_text(trial.model_dump_json(indent=2), encoding="utf-8")

    if breakdown is not None:
        (trial_dir / "verifier" / "test_breakdown.json").write_text(
            json.dumps(breakdown), encoding="utf-8"
        )
        (trial_dir / "verifier" / "reward.txt").write_text(
            f"{breakdown.get('reward', 0)}\n", encoding="utf-8"
        )
    if agent_exit_code is not None:
        (trial_dir / "agent" / "exit-code.txt").write_text(
            agent_exit_code, encoding="utf-8"
        )
    return trial_dir


def test_parse_harbor_run_artifacts_enforces_strict_nop_and_oracle_rules(
    tmp_path: Path,
) -> None:
    nop_dir = tmp_path / "nop_pass"
    _write_fake_trial(
        nop_dir,
        slug="command-aliases",
        reward_map={"reward": 0.0},
        breakdown={
            "reward": 0,
            "upstream_integrity_ok": True,
            "pass_to_pass_total": 10,
            "pass_to_pass_passed": 10,
            "pass_to_pass_failed": 0,
            "pass_to_pass_skipped": 0,
            "pass_to_pass_missing": 0,
            "fail_to_pass_total": 5,
            "fail_to_pass_passed": 0,
            "fail_to_pass_failed": 5,
            "fail_to_pass_skipped": 0,
            "fail_to_pass_missing": 0,
        },
    )
    nop_res = parse_harbor_run_artifacts(
        slug="command-aliases",
        mode="nop",
        command="harbor run ...",
        output_dir=nop_dir,
        harbor_exit_code=0,
    )
    assert nop_res.passed is True
    assert nop_res.actual_reward == 0.0

    # Regression failure in NOP with reward=0.0 must FAIL strict Phase 5 rules
    nop_reg_dir = tmp_path / "nop_reg_fail"
    _write_fake_trial(
        nop_reg_dir,
        slug="command-aliases",
        reward_map={"reward": 0.0},
        breakdown={
            "reward": 0,
            "upstream_integrity_ok": True,
            "pass_to_pass_total": 10,
            "pass_to_pass_passed": 9,
            "pass_to_pass_failed": 1,
            "pass_to_pass_skipped": 0,
            "pass_to_pass_missing": 0,
            "fail_to_pass_total": 5,
            "fail_to_pass_passed": 0,
            "fail_to_pass_failed": 5,
            "fail_to_pass_skipped": 0,
            "fail_to_pass_missing": 0,
        },
    )
    nop_reg = parse_harbor_run_artifacts(
        slug="command-aliases",
        mode="nop",
        command="harbor run ...",
        output_dir=nop_reg_dir,
        harbor_exit_code=0,
    )
    assert nop_reg.passed is False
    assert any("Regression tests did not pass cleanly" in n for n in nop_reg.notes)

    # Null reward fails
    oracle_null_dir = tmp_path / "oracle_null"
    _write_fake_trial(
        oracle_null_dir,
        slug="command-aliases",
        reward_map=None,
        breakdown=None,
    )
    oracle_null = parse_harbor_run_artifacts(
        slug="command-aliases",
        mode="oracle",
        command="harbor run ...",
        output_dir=oracle_null_dir,
        harbor_exit_code=1,
    )
    assert oracle_null.passed is False
    assert oracle_null.actual_reward is None

    # Clean oracle pass
    oracle_ok_dir = tmp_path / "oracle_ok"
    _write_fake_trial(
        oracle_ok_dir,
        slug="command-aliases",
        reward_map={"reward": 1.0},
        breakdown={
            "reward": 1,
            "upstream_integrity_ok": True,
            "pass_to_pass_total": 10,
            "pass_to_pass_passed": 10,
            "pass_to_pass_failed": 0,
            "pass_to_pass_skipped": 0,
            "pass_to_pass_missing": 0,
            "fail_to_pass_total": 5,
            "fail_to_pass_passed": 5,
            "fail_to_pass_failed": 0,
            "fail_to_pass_skipped": 0,
            "fail_to_pass_missing": 0,
        },
    )
    oracle_ok = parse_harbor_run_artifacts(
        slug="command-aliases",
        mode="oracle",
        command="harbor run ...",
        output_dir=oracle_ok_dir,
        harbor_exit_code=0,
    )
    assert oracle_ok.passed is True
    assert oracle_ok.actual_reward == 1.0


def test_evidence_writers_emit_json_and_markdown_table(tmp_path: Path) -> None:
    nop_dir = tmp_path / "r_nop"
    _write_fake_trial(
        nop_dir,
        slug="command-aliases",
        reward_map={"reward": 0.0},
        breakdown={
            "reward": 0,
            "upstream_integrity_ok": True,
            "pass_to_pass_total": 5,
            "pass_to_pass_passed": 5,
            "fail_to_pass_total": 2,
            "fail_to_pass_passed": 0,
            "fail_to_pass_failed": 2,
        },
    )
    orc_dir = tmp_path / "r_orc"
    _write_fake_trial(
        orc_dir,
        slug="command-aliases",
        reward_map={"reward": 1.0},
        breakdown={
            "reward": 1,
            "upstream_integrity_ok": True,
            "pass_to_pass_total": 5,
            "pass_to_pass_passed": 5,
            "fail_to_pass_total": 2,
            "fail_to_pass_passed": 2,
            "fail_to_pass_failed": 0,
        },
    )
    nop = parse_harbor_run_artifacts(
        slug="command-aliases",
        mode="nop",
        command="harbor run nop",
        output_dir=nop_dir,
        harbor_exit_code=0,
    )
    orc = parse_harbor_run_artifacts(
        slug="command-aliases",
        mode="oracle",
        command="harbor run oracle",
        output_dir=orc_dir,
        harbor_exit_code=0,
    )

    ev_root = tmp_path / "evidence"
    report = Phase5ReportData(
        repo_url="https://github.com/pallets/click",
        base_commit=DEFAULT_BASE_COMMIT,
        harbor_version="0.25.0",
        task_root=str(tmp_path / "tasks"),
        harbor_runs_root=str(tmp_path / "runs"),
        evidence_root=str(ev_root),
        tasks=[
            Phase5TaskSummary(
                slug="command-aliases",
                task_dir=str(tmp_path / "tasks" / "command-aliases"),
                nop_run=nop,
                oracle_run=orc,
                passed=True,
            )
        ],
        exact_five_packages_intact=True,
        all_harbor_lint_clean=True,
        all_manifests_and_patches_intact=True,
        click_repo_clean=True,
        click_head_commit=DEFAULT_BASE_COMMIT,
        all_passed=True,
    )
    json_path, md_path = write_phase5_evidence(report)
    assert json_path.is_file()
    assert md_path.is_file()
    md = render_phase5_markdown(report)
    assert "`command-aliases`" in md
    assert "`0.0`" in md
    assert "`1.0`" in md


def test_run_or_reuse_mode_preserves_failed_attempts_and_reruns_compact_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import code_factory.phase5_runner as p5

    runs_root = tmp_path / "harbor_runs"
    legacy_failed = runs_root / "cli-runner-scripted-prompts-and-helpers" / "oracle"
    _write_fake_trial(
        legacy_failed,
        slug="cli-runner-scripted-prompts-and-helpers",
        reward_map=None,
        breakdown=None,
    )

    executed_dirs: list[Path] = []

    def _fake_exec(
        *, task_dir: Path, slug: str, mode: str, output_dir: Path
    ) -> HarborRunAttempt:
        executed_dirs.append(output_dir)
        return HarborRunAttempt(
            slug=slug,
            mode="oracle",
            command=f"harbor run -p {task_dir} -a {mode} -o {output_dir}",
            output_dir=str(output_dir),
            harbor_exit_code=0,
            expected_reward=1.0,
            actual_reward=1.0,
            upstream_integrity_ok=True,
            p2p_total=5,
            p2p_passed=5,
            f2p_total=2,
            f2p_passed=2,
            passed=True,
        )

    monkeypatch.setattr(p5, "execute_harbor_run", _fake_exec)
    failed_attempts: list[HarborRunAttempt] = []
    res = _run_or_reuse_mode(
        task_dir=tmp_path / "tasks" / "cli-runner-scripted-prompts-and-helpers",
        slug="cli-runner-scripted-prompts-and-helpers",
        task_index=5,
        mode="oracle",
        runs_root=runs_root,
        reuse_existing_passed=True,
        failed_attempts=failed_attempts,
    )
    assert res.passed is True
    assert executed_dirs == [runs_root / "t5-oracle"]
    assert len(failed_attempts) == 1
    assert failed_attempts[0].output_dir == str(legacy_failed)
