"""Layer A repository-independent task generation and validation engine."""

from __future__ import annotations

import ast
from collections.abc import Sequence
from pathlib import Path

from code_factory.adapters.base import RepositoryAdapter
from code_factory.analyzer.models import RepoProfile
from code_factory.config import FactoryPaths, TargetRepoPolicy
from code_factory.git_ops import assert_clean_worktree
from code_factory.ideation.discovery import discover_and_evaluate
from code_factory.ideation.diversity import analyze_diversity
from code_factory.ideation.llm_client import LLMClient
from code_factory.ideation.models import (
    DiversityReport,
    EvaluatedCandidate,
    FeatureCandidate,
)
from code_factory.strategies.base import ArtifactValidationError, StrategyRegistry
from code_factory.strategies.test_validator import validate_feature_tests_candidate
from code_factory.synthesis.models import (
    FeatureTestBundle,
    Phase3ReportData,
    ReferencePatch,
    StageCValidationReport,
    SynthesizedTaskResult,
    TaskSpecification,
)


def _private_symbols_added_by_patch(patch_text: str) -> list[str]:
    """Extract newly added private `def _*` names in unified diffs for independence checks."""
    private_names: set[str] = set()
    for line in patch_text.splitlines():
        if line.startswith("+def _") or line.startswith("+    def _"):
            header = line.lstrip("+").strip()
            name = header[4:].split("(", 1)[0].strip()
            if name.startswith("_") and not (name.startswith("__") and name.endswith("__")):
                private_names.add(name)
    return sorted(private_names)


def _validate_test_independence_against_patch(
    spec: TaskSpecification,
    patch: ReferencePatch,
    tests_bundle: FeatureTestBundle,
) -> None:
    """Verify tests compile cleanly and do not reference newly introduced patch internals."""
    ast.parse(tests_bundle.test_source, filename=tests_bundle.test_filename)
    private_symbols = _private_symbols_added_by_patch(patch.patch_text)
    contract_text = " ".join(spec.public_api_contract) + "\n" + spec.instruction_markdown
    disallowed = [sym for sym in private_symbols if sym not in contract_text]
    valid, _ids, errors = validate_feature_tests_candidate(
        test_filename=tests_bundle.test_filename,
        test_source=tests_bundle.test_source,
        spec=spec,
        forbidden_symbols=disallowed,
    )
    if not valid:
        raise ArtifactValidationError(
            f"Feature tests for {spec.slug!r} failed independence check: {'; '.join(errors)}"
        )


def _rejection_reason(eval_map: dict[str, EvaluatedCandidate], slug: str) -> str:
    item = eval_map.get(slug)
    if item is None:
        return "missing from candidates"
    if not item.bug_fix_gate.passed:
        return "; ".join(item.bug_fix_gate.reasons)
    return item.novelty_evidence.justification


def _pick_alternative(
    ordered_pool: list[str], reserved: set[str], selected: list[FeatureCandidate]
) -> str | None:
    chosen_slugs = {c.slug for c in selected}
    for cand_slug in ordered_pool:
        if cand_slug not in reserved and cand_slug not in chosen_slugs:
            return cand_slug
    return None


def _pick_diverse_candidates(
    evaluated: list[EvaluatedCandidate],
    diversity: DiversityReport,
    *,
    target_count: int,
    preferred_slugs: Sequence[str] | None,
) -> tuple[list[FeatureCandidate], dict[str, str]]:
    by_slug = {item.candidate.slug: item.candidate for item in evaluated if item.accepted}
    rec = (
        list(diversity.recommended_selection.selected_slugs)
        if diversity.recommended_selection
        else []
    )
    ordered_pool = [*rec, *(c for c in by_slug if c not in rec)]

    if not preferred_slugs:
        chosen = [by_slug[s] for s in ordered_pool[:target_count] if s in by_slug]
        if len(chosen) != target_count:
            raise RuntimeError(
                f"Expected {target_count} accepted candidates, got {len(chosen)}."
            )
        return chosen, {}

    return _resolve_preferred_with_fallback(
        evaluated=evaluated,
        by_slug=by_slug,
        ordered_pool=ordered_pool,
        preferred_slugs=preferred_slugs,
        target_count=target_count,
    )


def _resolve_preferred_with_fallback(
    *,
    evaluated: list[EvaluatedCandidate],
    by_slug: dict[str, FeatureCandidate],
    ordered_pool: list[str],
    preferred_slugs: Sequence[str],
    target_count: int,
) -> tuple[list[FeatureCandidate], dict[str, str]]:
    eval_map = {item.candidate.slug: item for item in evaluated}
    selected: list[FeatureCandidate] = []
    replacements: dict[str, str] = {}
    reserved = set(preferred_slugs)

    for slug in preferred_slugs:
        if slug in by_slug:
            selected.append(by_slug[slug])
            continue
        alt = _pick_alternative(ordered_pool, reserved, selected)
        if alt is None:
            raise RuntimeError(f"Preferred candidate {slug!r} rejected; no alternative left.")
        replacements[slug] = f"replaced with {alt}: {_rejection_reason(eval_map, slug)}"
        selected.append(by_slug[alt])

    if len(selected) != target_count:
        raise RuntimeError(f"Expected {target_count} selected candidates, got {len(selected)}.")
    return selected, replacements


class TaskGenerationEngine:
    """Repository-independent Layer A orchestration engine."""

    def __init__(
        self,
        *,
        adapter: RepositoryAdapter,
        registry: StrategyRegistry,
        llm_client: LLMClient | None = None,
    ) -> None:
        self.adapter = adapter
        self.registry = registry
        self.llm_client = llm_client

    def discover_and_select(
        self,
        profile: RepoProfile,
        repo_dir: Path,
        *,
        target_count: int = 5,
        extra_candidates: list[FeatureCandidate] | None = None,
        preferred_slugs: Sequence[str] | None = None,
    ) -> tuple[list[EvaluatedCandidate], list[FeatureCandidate], dict[str, str], DiversityReport]:
        """Discover, gate, verify novelty, and select N diverse feature candidates."""
        raw_candidates = self.adapter.discover_candidates(profile, repo_dir)
        evaluated = discover_and_evaluate(
            profile,
            repo_dir,
            extra_candidates=extra_candidates,
            base_candidates=raw_candidates,
            llm_client=self.llm_client,
        )
        accepted_pool = [item for item in evaluated if item.accepted]
        diversity = analyze_diversity(accepted_pool, target_count=target_count)
        selected, replacements = _pick_diverse_candidates(
            evaluated,
            diversity,
            target_count=target_count,
            preferred_slugs=preferred_slugs,
        )
        return evaluated, selected, replacements, diversity

    def synthesize_task(
        self,
        candidate: FeatureCandidate,
        profile: RepoProfile,
        repo_dir: Path,
        *,
        allow_llm_fallback: bool = True,
    ) -> tuple[TaskSpecification, ReferencePatch, FeatureTestBundle]:
        """Synthesize spec, validated patch, and independent tests via registered strategies."""
        spec_strategy = self.registry.resolve_spec_strategy(candidate, profile)
        spec = spec_strategy.synthesize_specification(
            candidate,
            profile,
            llm_client=self.llm_client,
            allow_fallback=allow_llm_fallback,
        )

        patch_strategy = self.registry.resolve_patch_strategy(spec)
        patch = patch_strategy.synthesize_patch(
            spec,
            repo_dir,
            llm_client=self.llm_client,
            allow_fallback=allow_llm_fallback,
        )
        if not patch.apply_check_passed:
            raise ArtifactValidationError(
                f"Patch for {spec.slug!r} did not pass apply check."
            )

        test_strategy = self.registry.resolve_test_strategy(spec, profile)
        tests_bundle = test_strategy.synthesize_tests(
            spec,
            profile,
            mandatory_regression_files=self.adapter.mandatory_regression_files(),
            llm_client=self.llm_client,
            allow_fallback=allow_llm_fallback,
        )
        _validate_test_independence_against_patch(spec, patch, tests_bundle)
        return spec, patch, tests_bundle

    def run_for_profile(
        self,
        profile: RepoProfile,
        paths: FactoryPaths,
        *,
        evaluated_candidates: list[EvaluatedCandidate] | None = None,
        target_count: int = 5,
        preferred_slugs: Sequence[str] | None = None,
        verify_in_sandbox: bool = True,
        verify_full_suite: bool = True,
        allow_llm_fallback: bool = True,
    ) -> Phase3ReportData:
        """Select candidates and synthesize + validate tasks from an analyzed RepoProfile."""
        if evaluated_candidates is None:
            _evaluated, selected, replacements, _div = self.discover_and_select(
                profile,
                paths.repo_dir,
                target_count=target_count,
                preferred_slugs=preferred_slugs,
            )
        else:
            accepted = [item for item in evaluated_candidates if item.accepted]
            diversity = analyze_diversity(accepted, target_count=target_count)
            selected, replacements = _pick_diverse_candidates(
                evaluated_candidates,
                diversity,
                target_count=target_count,
                preferred_slugs=preferred_slugs,
            )

        results: list[SynthesizedTaskResult] = []
        for candidate in selected:
            results.append(
                self._build_verified_result(
                    candidate,
                    profile,
                    paths,
                    verify_in_sandbox=verify_in_sandbox,
                    verify_full_suite=verify_full_suite,
                    allow_llm_fallback=allow_llm_fallback,
                )
            )
        assert_clean_worktree(paths.repo_dir)
        all_passed = len(results) == target_count and all(
            r.stage_c.passed and r.patch.apply_check_passed for r in results
        )
        return Phase3ReportData(
            base_commit=profile.integrity.head_commit,
            repo_url=profile.repo_url,
            selected_slugs=[c.slug for c in selected],
            replaced_shortlist_candidates=replacements,
            tasks=results,
            all_passed=all_passed,
        )

    def _build_verified_result(
        self,
        candidate: FeatureCandidate,
        profile: RepoProfile,
        paths: FactoryPaths,
        *,
        verify_in_sandbox: bool,
        verify_full_suite: bool,
        allow_llm_fallback: bool,
    ) -> SynthesizedTaskResult:
        spec, patch, tests_bundle = self.synthesize_task(
            candidate,
            profile,
            paths.repo_dir,
            allow_llm_fallback=allow_llm_fallback,
        )
        if not verify_in_sandbox:
            stub_report = StageCValidationReport(
                slug=spec.slug,
                base_commit=spec.base_commit,
                execution_environment="static_validation_only",
                patch_applies_cleanly=patch.apply_check_passed,
                baseline_p2p={"command": "skipped", "exit_code": 0},  # type: ignore[arg-type]
                baseline_f2p={"command": "skipped", "exit_code": 1},  # type: ignore[arg-type]
                patched_p2p={"command": "skipped", "exit_code": 0},  # type: ignore[arg-type]
                patched_f2p={"command": "skipped", "exit_code": 0},  # type: ignore[arg-type]
                passed=patch.apply_check_passed,
            )
            return SynthesizedTaskResult(
                specification=spec,
                patch=patch,
                tests=tests_bundle,
                stage_c=stub_report,
            )

        stage_c_report, linux_f2p, linux_p2p = self.adapter.run_sandbox_verification(
            spec,
            patch,
            tests_bundle,
            paths,
            verify_full_suite=verify_full_suite,
        )
        updated_tests = tests_bundle.model_copy(
            update={
                "fail_to_pass_ids": linux_f2p or tests_bundle.fail_to_pass_ids,
                "pass_to_pass_ids": linux_p2p or tests_bundle.pass_to_pass_ids,
            }
        )
        return SynthesizedTaskResult(
            specification=spec,
            patch=patch,
            tests=updated_tests,
            stage_c=stage_c_report,
        )

    def run_pipeline(
        self,
        paths: FactoryPaths | None = None,
        policy: TargetRepoPolicy | None = None,
        *,
        collect_nodes: bool = True,
        verify_in_sandbox: bool = True,
        verify_full_suite: bool = True,
        target_count: int = 5,
        preferred_slugs: Sequence[str] | None = None,
        allow_llm_fallback: bool = True,
    ) -> Phase3ReportData:
        """Execute full end-to-end repository analysis, discovery, synthesis, and verification."""
        resolved_paths = paths or FactoryPaths.from_root()
        resolved_policy = policy or TargetRepoPolicy()
        profile = self.adapter.analyze_repository(
            resolved_paths, resolved_policy, collect_nodes=collect_nodes
        )
        return self.run_for_profile(
            profile,
            resolved_paths,
            target_count=target_count,
            preferred_slugs=preferred_slugs,
            verify_in_sandbox=verify_in_sandbox,
            verify_full_suite=verify_full_suite,
            allow_llm_fallback=allow_llm_fallback,
        )
