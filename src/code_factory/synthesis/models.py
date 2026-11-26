"""Pydantic models for decoupled task specifications, patches, tests, and Stage C runs."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from code_factory.ideation.llm_client import GenerationProvenance


class TaskSpecification(BaseModel):
    """Complete feature specification and instruction.md content (zero patch code)."""

    model_config = ConfigDict(frozen=True)

    slug: str
    title: str
    subsystem: str
    archetype: str
    api_surface_pattern: str
    difficulty: Literal["medium", "hard"]
    base_commit: str
    problem_statement: str
    objective: str
    requirements: list[str] = Field(default_factory=list)
    public_api_contract: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    relevant_modules: list[str] = Field(default_factory=list)
    compatibility_constraints: list[str] = Field(default_factory=list)
    relevant_regression_tests: list[str] = Field(default_factory=list)
    instruction_markdown: str
    generation_mode: str = "deterministic_blueprint"
    provenance: GenerationProvenance | None = None


class ReferencePatch(BaseModel):
    """Unified Git diff implementing one TaskSpecification against base_commit."""

    model_config = ConfigDict(frozen=True)

    slug: str
    base_commit: str
    modified_files: list[str] = Field(default_factory=list)
    patch_text: str
    apply_check_passed: bool = False
    generator_mode: str = "deterministic_ast_diff"
    provenance: GenerationProvenance | None = None


class FeatureTestBundle(BaseModel):
    """Decoupled black-box feature pytest file and node IDs for fail_to_pass/pass_to_pass."""

    model_config = ConfigDict(frozen=True)

    slug: str
    test_filename: str
    test_source: str
    fail_to_pass_ids: list[str] = Field(default_factory=list)
    relevant_pass_to_pass_files: list[str] = Field(default_factory=list)
    pass_to_pass_ids: list[str] = Field(default_factory=list)
    generator_mode: str = "deterministic_black_box"
    provenance: GenerationProvenance | None = None


class PytestRunSummary(BaseModel):
    """Parsed pytest execution outcome inside a clean Stage C sandbox."""

    model_config = ConfigDict(frozen=True)

    command: str
    exit_code: int
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    errored: int = 0
    xfailed: int = 0
    deselected: int = 0
    duration_sec: float = 0.0
    stdout_tail: str = ""


class StageCValidationReport(BaseModel):
    """Dual-execution verification results (baseline vs patched) on Linux Docker."""

    model_config = ConfigDict(frozen=True)

    slug: str
    base_commit: str
    execution_environment: str
    patch_applies_cleanly: bool
    baseline_p2p: PytestRunSummary
    baseline_f2p: PytestRunSummary
    patched_p2p: PytestRunSummary
    patched_f2p: PytestRunSummary
    passed: bool
    notes: list[str] = Field(default_factory=list)


class SynthesizedTaskResult(BaseModel):
    """Complete Phase 3 deliverable for one of the 5 selected Click feature tasks."""

    model_config = ConfigDict(frozen=True)

    specification: TaskSpecification
    patch: ReferencePatch
    tests: FeatureTestBundle
    stage_c: StageCValidationReport


class Phase3ReportData(BaseModel):
    """Aggregated Phase 3 synthesis and Stage C validation bundle across 5 tasks."""

    model_config = ConfigDict(frozen=True)

    base_commit: str
    repo_url: str
    selected_slugs: list[str] = Field(default_factory=list)
    replaced_shortlist_candidates: dict[str, str] = Field(default_factory=dict)
    tasks: list[SynthesizedTaskResult] = Field(default_factory=list)
    all_passed: bool = False
