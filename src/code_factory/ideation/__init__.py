"""Deterministic feature ideation, novelty verification, and diversity analysis."""

from code_factory.ideation.discovery import (
    discover_and_evaluate,
    discover_feature_candidates,
    evaluate_bug_fix_gate,
    verify_candidate_novelty,
)
from code_factory.ideation.diversity import (
    analyze_diversity,
    compute_pairwise_overlaps,
    select_diverse_subset,
)
from code_factory.ideation.models import (
    DiversityReport,
    EvaluatedCandidate,
    FeatureCandidate,
    GateDecision,
    NoveltyEvidence,
    NoveltyProbe,
    PairwiseOverlap,
    Phase2ReportData,
    SelectionSetScore,
)

__all__ = [
    "DiversityReport",
    "EvaluatedCandidate",
    "FeatureCandidate",
    "GateDecision",
    "NoveltyEvidence",
    "NoveltyProbe",
    "PairwiseOverlap",
    "Phase2ReportData",
    "SelectionSetScore",
    "analyze_diversity",
    "compute_pairwise_overlaps",
    "discover_and_evaluate",
    "discover_feature_candidates",
    "evaluate_bug_fix_gate",
    "select_diverse_subset",
    "verify_candidate_novelty",
]
