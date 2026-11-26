"""Phase 3 orchestrator delegating Click synthesis through Layer A TaskGenerationEngine."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from code_factory.adapters.click_adapter import (
    ClickRepositoryAdapter,
    ensure_stage_c_image,
    run_stage_c_dual_execution,
)
from code_factory.config import FactoryPaths, TargetRepoPolicy
from code_factory.engine import TaskGenerationEngine, _pick_diverse_candidates
from code_factory.ideation.diversity import analyze_diversity
from code_factory.ideation.llm_client import LLMClient
from code_factory.ideation.models import EvaluatedCandidate, FeatureCandidate
from code_factory.phase2_runner import run_phase2_analysis
from code_factory.strategies.base import StrategyRegistry
from code_factory.strategies.defaults import build_default_click_registry
from code_factory.synthesis.models import (
    FeatureTestBundle,
    Phase3ReportData,
    ReferencePatch,
    StageCValidationReport,
    SynthesizedTaskResult,
    TaskSpecification,
)

SHORTLIST_SLUGS: tuple[str, ...] = (
    "command-aliases",
    "duration-param-type",
    "indeterminate-progressbar-spinner",
    "env-color-standards",
    "cli-runner-scripted-prompts-and-helpers",
)


def _write_task_stage_c_artifacts(
    artifacts_dir: Path, result: SynthesizedTaskResult
) -> None:
    """Persist intermediate Phase 3 artifacts strictly under workspace/phase3_artifacts/."""
    spec = result.specification
    task_dir = artifacts_dir / spec.slug
    tests_dir = task_dir / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)

    (task_dir / "specification.json").write_text(
        spec.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )
    (task_dir / "instruction.md").write_text(
        spec.instruction_markdown, encoding="utf-8", newline="\n"
    )
    (task_dir / "solution.patch").write_text(
        result.patch.patch_text, encoding="utf-8", newline="\n"
    )
    (tests_dir / result.tests.test_filename).write_text(
        result.tests.test_source, encoding="utf-8", newline="\n"
    )
    (tests_dir / "fail_to_pass.json").write_text(
        json.dumps(result.tests.fail_to_pass_ids, indent=2) + "\n", encoding="utf-8"
    )
    (tests_dir / "pass_to_pass.json").write_text(
        json.dumps(result.tests.pass_to_pass_ids, indent=2) + "\n", encoding="utf-8"
    )
    (task_dir / "stage_c_report.json").write_text(
        result.stage_c.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )


def select_verified_shortlist(
    evaluated: list[EvaluatedCandidate],
    preferred_slugs: tuple[str, ...] = SHORTLIST_SLUGS,
) -> tuple[list[FeatureCandidate], dict[str, str]]:
    """Verify each preferred shortlist candidate is accepted and diverse, replacing if needed."""
    accepted_pool = [item for item in evaluated if item.accepted]
    diversity = analyze_diversity(accepted_pool)
    return _pick_diverse_candidates(
        evaluated,
        diversity,
        target_count=5,
        preferred_slugs=preferred_slugs,
    )


class _ConfiguredClickAdapter(ClickRepositoryAdapter):
    """Adapter binding explicit Stage C callable so monkeypatched unit tests route cleanly."""

    def __init__(
        self,
        sandbox_runner: Callable[
            ..., tuple[StageCValidationReport, list[str], list[str]]
        ],
        resolved_tag: str,
    ) -> None:
        self._sandbox_runner = sandbox_runner
        self._resolved_tag = resolved_tag

    def run_sandbox_verification(
        self,
        spec: TaskSpecification,
        patch: ReferencePatch,
        tests_bundle: FeatureTestBundle,
        paths: FactoryPaths,
        *,
        verify_full_suite: bool = True,
    ) -> tuple[StageCValidationReport, list[str], list[str]]:
        return self._sandbox_runner(
            spec,
            patch,
            tests_bundle,
            paths,
            image_tag=self._resolved_tag,
            verify_full_suite=verify_full_suite,
        )


def run_phase3_pipeline(
    paths: FactoryPaths | None = None,
    policy: TargetRepoPolicy | None = None,
    *,
    llm_client: LLMClient | None = None,
    registry: StrategyRegistry | None = None,
    artifacts_dir: Path | None = None,
    image_tag: str | None = None,
    verify_full_suite: bool = True,
    write_artifacts: bool = True,
    preferred_slugs: tuple[str, ...] | None = SHORTLIST_SLUGS,
) -> Phase3ReportData:
    """Execute Phase 3 via reusable Layer A TaskGenerationEngine + Layer B/C strategies."""
    resolved_paths = paths or FactoryPaths.from_root()
    resolved_policy = policy or TargetRepoPolicy()

    phase2 = run_phase2_analysis(
        resolved_paths,
        resolved_policy,
        collect_nodes=True,
        write_artifacts=True,
    )
    profile = phase2.repo_profile
    resolved_tag = ensure_stage_c_image(
        resolved_paths,
        profile.integrity.head_commit,
        image_tag=image_tag,
    )
    adapter = _ConfiguredClickAdapter(run_stage_c_dual_execution, resolved_tag)
    engine = TaskGenerationEngine(
        adapter=adapter,
        registry=registry or build_default_click_registry(),
        llm_client=llm_client,
    )
    report = engine.run_for_profile(
        profile,
        resolved_paths,
        evaluated_candidates=phase2.evaluated_candidates,
        target_count=5,
        preferred_slugs=preferred_slugs,
        verify_in_sandbox=True,
        verify_full_suite=verify_full_suite,
    )

    target_artifacts = artifacts_dir or (resolved_paths.workspace_dir / "phase3_artifacts")
    if write_artifacts:
        target_artifacts.mkdir(parents=True, exist_ok=True)
        for item in report.tasks:
            _write_task_stage_c_artifacts(target_artifacts, item)
        (target_artifacts / "phase3_report.json").write_text(
            report.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
    return report
