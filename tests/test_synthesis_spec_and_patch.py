"""Unit tests for Stage A spec generation and Stage B1 reference patch synthesis."""

from __future__ import annotations

import json
from dataclasses import dataclass

import pytest

from code_factory.config import DEFAULT_BASE_COMMIT, FactoryPaths
from code_factory.git_ops import get_working_tree_status
from code_factory.ideation.llm_client import LLMMessage, LLMProvenanceRecord
from code_factory.phase2_runner import run_phase2_analysis
from code_factory.phase3_runner import SHORTLIST_SLUGS
from code_factory.strategies.base import StrategyNotFoundError
from code_factory.synthesis.patch_generator import (
    PatchGenerationError,
    generate_reference_patch,
)
from code_factory.synthesis.spec_generator import generate_task_specification


@dataclass
class _StubLLMClient:
    response_json: str

    def is_configured(self) -> bool:
        return True

    def generate_text(
        self, stage: str, messages: list[LLMMessage]
    ) -> tuple[str, LLMProvenanceRecord]:
        return self.response_json, LLMProvenanceRecord(
            stage=stage,
            provider="stub_provider",
            model="stub-model",
            prompt_chars=sum(len(m.content) for m in messages),
            response_chars=len(self.response_json),
            used_external_llm=True,
        )


def test_spec_and_patch_generators_for_all_shortlist_tasks() -> None:
    paths = FactoryPaths.from_root()
    phase2 = run_phase2_analysis(paths, collect_nodes=False, write_artifacts=False)
    profile = phase2.repo_profile
    by_slug = {item.candidate.slug: item.candidate for item in phase2.evaluated_candidates}

    for slug in SHORTLIST_SLUGS:
        candidate = by_slug[slug]
        spec = generate_task_specification(candidate, profile)
        assert spec.slug == slug
        assert spec.base_commit == DEFAULT_BASE_COMMIT
        assert len(spec.requirements) >= 4
        assert len(spec.public_api_contract) >= 3
        assert len(spec.acceptance_criteria) >= 4
        assert f"# Task: {spec.title}" in spec.instruction_markdown
        assert "solution.patch" not in spec.instruction_markdown

        patch = generate_reference_patch(spec, paths.repo_dir)
        assert patch.apply_check_passed is True
        assert patch.modified_files == spec.relevant_modules
        assert f"diff --git a/{spec.relevant_modules[0]}" in patch.patch_text

    assert get_working_tree_status(paths.repo_dir) == []


def test_spec_generator_optional_llm_refinement_and_error_cases() -> None:
    paths = FactoryPaths.from_root()
    phase2 = run_phase2_analysis(paths, collect_nodes=False, write_artifacts=False)
    profile = phase2.repo_profile
    first_candidate = next(
        item.candidate
        for item in phase2.evaluated_candidates
        if item.candidate.slug == SHORTLIST_SLUGS[0]
    )

    payload = json.dumps(
        {
            "problem_statement": "Refined problem statement.",
            "objective": "Refined objective.",
            "requirements": ["Refined requirement A"],
            "acceptance_criteria": ["1. Refined criterion"],
        }
    )
    refined = generate_task_specification(
        first_candidate, profile, llm_client=_StubLLMClient(payload)
    )
    assert refined.generation_mode == "llm:stub_provider:stub-model"
    assert refined.problem_statement == "Refined problem statement."
    assert refined.public_api_contract  # Contract preserved intact from blueprint

    unseen_candidate = first_candidate.model_copy(update={"slug": "unseen-generic-slug"})
    generic_spec = generate_task_specification(unseen_candidate, profile)
    assert generic_spec.slug == "unseen-generic-slug"
    assert generic_spec.generation_mode == "deterministic_generic_candidate"
    assert generic_spec.provenance is not None
    assert generic_spec.provenance.strategy_id == "generic_python_spec"
    assert generic_spec.provenance.mode == "deterministic"

    # No offline strategy or LLM -> StrategyNotFoundError raised cleanly
    with pytest.raises(StrategyNotFoundError):
        generate_reference_patch(generic_spec, paths.repo_dir)

    bad_commit_spec = refined.model_copy(update={"base_commit": "0" * 40})
    with pytest.raises(PatchGenerationError):
        generate_reference_patch(bad_commit_spec, paths.repo_dir)
