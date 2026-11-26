"""Validated Pydantic models for feature discovery, novelty proof, and diversity."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from code_factory.analyzer.models import RepoProfile


class NoveltyProbe(BaseModel):
    """Exact symbols, parameters, and search terms verified against pinned source."""

    model_config = ConfigDict(frozen=True)

    symbol_checks: list[str] = Field(default_factory=list)
    parameter_checks: list[tuple[str, str, str]] = Field(default_factory=list)
    source_terms: list[str] = Field(default_factory=list)
    changes_terms: list[str] = Field(default_factory=list)


class NoveltyEvidence(BaseModel):
    """Empirical novelty verification evidence tied to Click source and CHANGES.md."""

    model_config = ConfigDict(frozen=True)

    checked_symbols: list[str] = Field(default_factory=list)
    existing_symbol_hits: list[str] = Field(default_factory=list)
    checked_parameters: list[str] = Field(default_factory=list)
    existing_parameter_hits: list[str] = Field(default_factory=list)
    checked_source_terms: list[str] = Field(default_factory=list)
    source_term_hits: list[str] = Field(default_factory=list)
    changes_term_hits: list[str] = Field(default_factory=list)
    is_novel: bool
    justification: str


class GateDecision(BaseModel):
    """Result from a deterministic eligibility or prohibition gate."""

    model_config = ConfigDict(frozen=True)

    passed: bool
    reasons: list[str] = Field(default_factory=list)


class FeatureCandidate(BaseModel):
    """Structured candidate feature proposal grounded in Click's AST profile."""

    model_config = ConfigDict(frozen=True)

    slug: str
    title: str
    subsystem: str
    archetype: str
    api_surface_pattern: str
    difficulty: Literal["medium", "hard"]
    proposal_kind: Literal[
        "net_new_feature", "bug_fix", "regression_fix", "refactor_only"
    ] = "net_new_feature"
    is_bug_fix: bool = False
    summary: str
    rationale: str
    target_files: list[str] = Field(default_factory=list)
    target_symbols: list[str] = Field(default_factory=list)
    new_public_api: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    import_invariant_notes: list[str] = Field(default_factory=list)
    info_dict_invariant_notes: list[str] = Field(default_factory=list)
    probe: NoveltyProbe = Field(default_factory=NoveltyProbe)
    detector_evidence: str


class EvaluatedCandidate(BaseModel):
    """Candidate feature paired with its bug-fix gate and upstream novelty proof."""

    model_config = ConfigDict(frozen=True)

    candidate: FeatureCandidate
    bug_fix_gate: GateDecision
    novelty_evidence: NoveltyEvidence
    accepted: bool


class PairwiseOverlap(BaseModel):
    """Overlap metrics between two feature candidates."""

    model_config = ConfigDict(frozen=True)

    slug_a: str
    slug_b: str
    file_jaccard: float
    shared_files: list[str] = Field(default_factory=list)
    shared_symbols: list[str] = Field(default_factory=list)
    same_subsystem: bool
    same_archetype: bool
    same_api_pattern: bool
    overlap_flags: list[str] = Field(default_factory=list)


class SelectionSetScore(BaseModel):
    """Combinatorial evaluation result for a candidate subset of size N."""

    model_config = ConfigDict(frozen=True)

    selected_slugs: list[str] = Field(default_factory=list)
    distinct_subsystems: list[str] = Field(default_factory=list)
    distinct_archetypes: list[str] = Field(default_factory=list)
    distinct_api_patterns: list[str] = Field(default_factory=list)
    max_pairwise_file_jaccard: float
    mean_pairwise_file_jaccard: float
    total_symbol_overlaps: int
    difficulty_mix: dict[str, int] = Field(default_factory=dict)
    diversity_score: float
    satisfies_constraints: bool


class DiversityReport(BaseModel):
    """Categorization, pairwise overlap matrix, and deterministic 5-task recommendation."""

    model_config = ConfigDict(frozen=True)

    candidate_count: int
    viable_count: int
    subsystem_counts: dict[str, int] = Field(default_factory=dict)
    archetype_counts: dict[str, int] = Field(default_factory=dict)
    api_pattern_counts: dict[str, int] = Field(default_factory=dict)
    pairwise_overlaps: list[PairwiseOverlap] = Field(default_factory=list)
    overlapping_pairs: list[PairwiseOverlap] = Field(default_factory=list)
    recommended_selection: SelectionSetScore | None = None
    valid_combination_count: int
    selection_algorithm_summary: str


class Phase2ReportData(BaseModel):
    """Top-level bundle produced by Phase 2 analysis and feature discovery."""

    model_config = ConfigDict(frozen=True)

    repo_profile: RepoProfile
    evaluated_candidates: list[EvaluatedCandidate] = Field(default_factory=list)
    diversity: DiversityReport
