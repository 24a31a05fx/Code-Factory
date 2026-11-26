"""Unit tests for Click Docker adapter and Phase 3 runner orchestration."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import code_factory.adapters.click_adapter as click_adapter
import code_factory.phase3_runner as phase3_runner
from code_factory.analyzer.models import RepoProfile
from code_factory.config import DEFAULT_BASE_COMMIT, FactoryPaths
from code_factory.ideation.models import EvaluatedCandidate, GateDecision
from code_factory.phase2_runner import run_phase2_analysis
from code_factory.synthesis.models import FeatureTestBundle, ReferencePatch, StageCValidationReport
from code_factory.synthesis.patch_generator import generate_reference_patch
from code_factory.synthesis.spec_generator import generate_task_specification
from code_factory.synthesis.test_generator import generate_feature_tests


def test_parse_stage_c_container_payload_and_image_tag() -> None:
    tag = click_adapter.default_stage_c_image_tag(DEFAULT_BASE_COMMIT)
    assert tag == f"code-factory-click-stage-c:{DEFAULT_BASE_COMMIT[:12]}"

    raw = (
        "some pytest logs\n"
        f"{click_adapter._JSON_START}"
        '{"patch_applies_cleanly": true, "f2p_nodes": ["tests/t.py::test_a"]}'
        f"{click_adapter._JSON_END}\n"
    )
    parsed = click_adapter.parse_stage_c_container_payload(raw)
    assert parsed["patch_applies_cleanly"] is True
    assert parsed["f2p_nodes"] == ["tests/t.py::test_a"]

    with pytest.raises(click_adapter.StageCValidationError):
        click_adapter.parse_stage_c_container_payload("no payload markers here")


def test_select_verified_shortlist_handles_acceptance_and_replacement() -> None:
    paths = FactoryPaths.from_root()
    phase2 = run_phase2_analysis(paths, collect_nodes=False, write_artifacts=False)
    evaluated = list(phase2.evaluated_candidates)

    selected, replacements = phase3_runner.select_verified_shortlist(evaluated)
    assert [c.slug for c in selected] == list(phase3_runner.SHORTLIST_SLUGS)
    assert replacements == {}

    # Reject one shortlist candidate and verify automatic diverse replacement
    modified: list[EvaluatedCandidate] = []
    for item in evaluated:
        if item.candidate.slug == "env-color-standards":
            modified.append(
                item.model_copy(
                    update={
                        "accepted": False,
                        "bug_fix_gate": GateDecision(
                            passed=False, reasons=["Simulated shortlist disqualification"]
                        ),
                    }
                )
            )
        else:
            modified.append(item)

    alt_selected, alt_replacements = phase3_runner.select_verified_shortlist(modified)
    assert len(alt_selected) == 5
    assert "env-color-standards" in alt_replacements
    assert "Simulated shortlist disqualification" in alt_replacements["env-color-standards"]


def test_run_stage_c_dual_execution_detects_baseline_f2p_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = FactoryPaths.from_root()
    phase2 = run_phase2_analysis(paths, collect_nodes=False, write_artifacts=False)
    profile: RepoProfile = phase2.repo_profile
    cand = next(
        e.candidate
        for e in phase2.evaluated_candidates
        if e.candidate.slug == "command-aliases"
    )
    spec = generate_task_specification(cand, profile)
    patch = generate_reference_patch(spec, paths.repo_dir)
    bundle = generate_feature_tests(spec, profile)

    monkeypatch.setattr(
        click_adapter, "ensure_stage_c_image", lambda p, sha, image_tag=None: "img:test"
    )

    def _fake_container(
        *,
        image_tag: str,
        mode: str,
        patch_text: str,
        test_bundle: FeatureTestBundle,
        verify_full_suite: bool,
    ) -> dict[str, object]:
        nodes = ["tests/t.py::test_1", "tests/t.py::test_2"]
        if mode == "baseline":
            return {
                "patch_applies_cleanly": True,
                "f2p_nodes": nodes,
                "p2p_nodes": ["tests/test_imports.py::test_light_imports"],
                "p2p_summary": {"command": "pytest", "exit_code": 0, "passed": 1, "failed": 0},
                "f2p_summary": {"command": "pytest", "exit_code": 1, "passed": 1, "failed": 1},
            }
        return {
            "patch_applies_cleanly": True,
            "f2p_nodes": nodes,
            "p2p_nodes": ["tests/test_imports.py::test_light_imports"],
            "p2p_summary": {"command": "pytest", "exit_code": 0, "passed": 1, "failed": 0},
            "f2p_summary": {"command": "pytest", "exit_code": 0, "passed": 2, "failed": 0},
        }

    monkeypatch.setattr(click_adapter, "_run_container_phase", _fake_container)
    report, _, _ = click_adapter.run_stage_c_dual_execution(spec, patch, bundle, paths)
    assert report.passed is False
    assert any("did not fail 100%" in note for note in report.notes)


def test_run_phase3_pipeline_orchestration_with_mocked_docker(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    paths = FactoryPaths.from_root()
    fake_artifacts = tmp_path / "phase3_artifacts"

    monkeypatch.setattr(
        phase3_runner,
        "ensure_stage_c_image",
        lambda p, sha, image_tag=None: "img:mock",
    )

    def _fake_stage_c(
        spec: object,
        patch: ReferencePatch,
        tests_bundle: FeatureTestBundle,
        p: FactoryPaths,
        *,
        image_tag: str | None = None,
        verify_full_suite: bool = True,
    ) -> tuple[StageCValidationReport, list[str], list[str]]:
        f2p = list(tests_bundle.fail_to_pass_ids)
        p2p = ["tests/test_imports.py::test_light_imports"]
        report = StageCValidationReport(
            slug=patch.slug,
            base_commit=patch.base_commit,
            execution_environment="docker:img:mock",
            patch_applies_cleanly=True,
            baseline_p2p={  # type: ignore[arg-type]
                "command": "pytest p2p",
                "exit_code": 0,
                "passed": 1,
            },
            baseline_f2p={  # type: ignore[arg-type]
                "command": "pytest f2p",
                "exit_code": 1,
                "passed": 0,
                "failed": len(f2p),
            },
            patched_p2p={  # type: ignore[arg-type]
                "command": "pytest p2p",
                "exit_code": 0,
                "passed": 1,
            },
            patched_f2p={  # type: ignore[arg-type]
                "command": "pytest f2p",
                "exit_code": 0,
                "passed": len(f2p),
            },
            passed=True,
        )
        return report, f2p, p2p

    monkeypatch.setattr(phase3_runner, "run_stage_c_dual_execution", _fake_stage_c)
    monkeypatch.setattr(
        phase3_runner,
        "run_phase2_analysis",
        lambda p, pol, collect_nodes=True, write_artifacts=True: run_phase2_analysis(
            p, pol, collect_nodes=False, write_artifacts=False
        ),
    )

    report = phase3_runner.run_phase3_pipeline(
        paths,
        artifacts_dir=fake_artifacts,
        verify_full_suite=True,
        write_artifacts=True,
    )
    assert report.all_passed is True
    assert len(report.selected_slugs) == 5
    assert (fake_artifacts / "phase3_report.json").is_file()

    for slug in report.selected_slugs:
        task_dir = fake_artifacts / slug
        assert (task_dir / "instruction.md").is_file()
        assert (task_dir / "solution.patch").is_file()
        assert (task_dir / "stage_c_report.json").is_file()
        f2p_loaded = json.loads((task_dir / "tests" / "fail_to_pass.json").read_text())
        assert isinstance(f2p_loaded, list) and len(f2p_loaded) > 0
