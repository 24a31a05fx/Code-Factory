"""Generic specification strategy supporting arbitrary candidates offline and via LLM."""

from __future__ import annotations

from code_factory.analyzer.models import RepoProfile
from code_factory.ideation.llm_client import (
    GenerationProvenance,
    LLMClient,
    LLMMessage,
    StructuredSpecPayload,
)
from code_factory.ideation.models import FeatureCandidate
from code_factory.synthesis.models import TaskSpecification


def render_instruction_markdown(spec: TaskSpecification) -> str:
    """Render clean Harbor-compatible instruction.md solely from TaskSpecification."""
    reqs = "\n".join(f"- {r}" for r in spec.requirements)
    apis = "\n".join(f"- {a}" for a in spec.public_api_contract)
    criteria = "\n".join(spec.acceptance_criteria)
    mods = "\n".join(f"- `{m}`" for m in spec.relevant_modules)
    constraints = "\n".join(f"- {c}" for c in spec.compatibility_constraints)
    return (
        f"# Task: {spec.title}\n\n"
        f"**Task ID**: `{spec.slug}` | **Subsystem**: `{spec.subsystem}` | "
        f"**Difficulty**: `{spec.difficulty}`\n\n"
        f"## Problem Statement\n\n{spec.problem_statement}\n\n"
        f"## Feature Objective\n\n{spec.objective}\n\n"
        f"## Public API Contract\n\n{apis}\n\n"
        f"## Implementation Requirements\n\n{reqs}\n\n"
        f"## Acceptance Criteria\n\n{criteria}\n\n"
        f"## Relevant Click Modules\n\n{mods}\n\n"
        f"## Compatibility & Invariant Constraints\n\n{constraints}\n"
    )


def _baseline_spec_from_candidate(
    candidate: FeatureCandidate,
    profile: RepoProfile,
) -> TaskSpecification:
    """Construct a structured TaskSpecification deterministically from any FeatureCandidate."""
    if not candidate.target_files or not candidate.new_public_api:
        raise ValueError(
            f"Candidate {candidate.slug!r} must declare target_files and new_public_api."
        )
    sub_tests = list(profile.tests.test_files_by_subsystem.get(candidate.subsystem, []))
    regression_files = list(dict.fromkeys(sub_tests))
    problem_statement = candidate.rationale.strip() or candidate.summary.strip()
    objective = candidate.summary.strip()
    requirements = [
        f"Expose and document public API surface: {', '.join(candidate.new_public_api)}.",
        f"Implement changes cleanly within: {', '.join(candidate.target_files)}.",
        *(f"Satisfy requirement: {crit}" for crit in candidate.acceptance_criteria),
    ]
    acceptance_criteria = [
        crit if crit.lstrip().startswith(f"{idx}.") else f"{idx}. {crit}"
        for idx, crit in enumerate(candidate.acceptance_criteria, start=1)
    ]
    constraints = [
        *candidate.import_invariant_notes,
        *candidate.info_dict_invariant_notes,
    ] or ["Preserve all existing upstream tests cleanly."]

    return TaskSpecification(
        slug=candidate.slug,
        title=candidate.title,
        subsystem=candidate.subsystem,
        archetype=candidate.archetype,
        api_surface_pattern=candidate.api_surface_pattern,
        difficulty=candidate.difficulty,
        base_commit=profile.integrity.head_commit,
        problem_statement=problem_statement,
        objective=objective,
        requirements=requirements,
        public_api_contract=list(candidate.new_public_api),
        acceptance_criteria=acceptance_criteria,
        relevant_modules=list(candidate.target_files),
        compatibility_constraints=constraints,
        relevant_regression_tests=regression_files,
        instruction_markdown="",
        generation_mode="deterministic_generic_candidate",
    )


def _spec_fallback(
    base_spec: TaskSpecification, strategy_id: str, reason: str
) -> TaskSpecification:
    prov = GenerationProvenance(
        stage="spec",
        strategy_id=strategy_id,
        mode="deterministic_fallback",
        fallback_reason=reason,
    )
    completed = base_spec.model_copy(
        update={"generation_mode": f"deterministic_fallback:{strategy_id}", "provenance": prov}
    )
    return completed.model_copy(
        update={"instruction_markdown": render_instruction_markdown(completed)}
    )


def apply_optional_llm_spec_refinement(
    base_spec: TaskSpecification,
    candidate: FeatureCandidate,
    profile: RepoProfile,
    *,
    strategy_id: str,
    llm_client: LLMClient | None,
    allow_fallback: bool = True,
) -> TaskSpecification:
    """Refine a baseline specification with configured LLM or record deterministic provenance."""
    if llm_client is None or not llm_client.is_configured():
        prov = GenerationProvenance(stage="spec", strategy_id=strategy_id, mode="deterministic")
        completed = base_spec.model_copy(update={"provenance": prov})
        return completed.model_copy(
            update={"instruction_markdown": render_instruction_markdown(completed)}
        )

    messages = [
        LLMMessage(
            role="system",
            content=(
                "Produce clean feature specification JSON matching StructuredSpecPayload "
                "(problem_statement, objective, requirements, acceptance_criteria) without "
                "altering public API names or signatures."
            ),
        ),
        LLMMessage(
            role="user",
            content=(
                f"Feature: {candidate.slug} ({candidate.title})\n"
                f"Base SHA: {profile.integrity.head_commit}\n"
                f"Problem: {base_spec.problem_statement}\nObjective: {base_spec.objective}\n"
                f"API: {base_spec.public_api_contract}\nReqs: {base_spec.requirements}\n"
                f"Criteria: {base_spec.acceptance_criteria}\n"
            ),
        ),
    ]
    try:
        raw_text, call_prov = llm_client.generate_text("spec_generator", messages)
        parsed = StructuredSpecPayload.parse_json_response(raw_text)
    except Exception as exc:
        if not allow_fallback:
            raise RuntimeError(f"LLM spec synthesis failed for {candidate.slug!r}: {exc}") from exc
        return _spec_fallback(base_spec, strategy_id, f"{type(exc).__name__}: {exc}")

    prov = GenerationProvenance(
        stage="spec",
        strategy_id=strategy_id,
        mode="llm",
        provider=call_prov.provider,
        model=call_prov.model,
        prompt_chars=call_prov.prompt_chars,
        response_chars=call_prov.response_chars,
    )
    updated = base_spec.model_copy(
        update={
            "problem_statement": parsed.problem_statement,
            "objective": parsed.objective,
            "requirements": parsed.requirements or list(base_spec.requirements),
            "acceptance_criteria": (
                parsed.acceptance_criteria or list(base_spec.acceptance_criteria)
            ),
            "generation_mode": f"llm:{call_prov.provider}:{call_prov.model}",
            "provenance": prov,
        }
    )
    return updated.model_copy(update={"instruction_markdown": render_instruction_markdown(updated)})


class GenericPythonSpecStrategy:
    """Reusable SpecStrategy synthesizing structured specs from any FeatureCandidate."""

    strategy_id = "generic_python_spec"

    def supports_spec(self, candidate: FeatureCandidate, profile: RepoProfile) -> bool:
        del profile
        return bool(candidate.target_files and candidate.new_public_api)

    def synthesize_specification(
        self,
        candidate: FeatureCandidate,
        profile: RepoProfile,
        *,
        llm_client: LLMClient | None = None,
        allow_fallback: bool = True,
    ) -> TaskSpecification:
        base_spec = _baseline_spec_from_candidate(candidate, profile)
        return apply_optional_llm_spec_refinement(
            base_spec,
            candidate,
            profile,
            strategy_id=self.strategy_id,
            llm_client=llm_client,
            allow_fallback=allow_fallback,
        )
