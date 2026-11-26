"""Diversity analysis, overlap detection, and deterministic 5-task selection."""

from __future__ import annotations

import itertools
from collections import Counter

from code_factory.ideation.models import (
    DiversityReport,
    EvaluatedCandidate,
    FeatureCandidate,
    PairwiseOverlap,
    SelectionSetScore,
)


def _jaccard(items_a: set[str], items_b: set[str]) -> float:
    union = items_a | items_b
    if not union:
        return 0.0
    return round(len(items_a & items_b) / len(union), 4)


def compute_pairwise_overlaps(
    candidates: list[FeatureCandidate],
) -> list[PairwiseOverlap]:
    """Compute exact pairwise overlap metrics across target files, symbols, and axes."""
    overlaps: list[PairwiseOverlap] = []
    for a, b in itertools.combinations(candidates, 2):
        files_a = set(a.target_files)
        files_b = set(b.target_files)
        shared_files = sorted(files_a & files_b)
        jaccard = _jaccard(files_a, files_b)

        syms_a = set(a.target_symbols)
        syms_b = set(b.target_symbols)
        shared_symbols = sorted(syms_a & syms_b)

        same_subsystem = a.subsystem == b.subsystem
        same_archetype = a.archetype == b.archetype
        same_api_pattern = a.api_surface_pattern == b.api_surface_pattern

        flags: list[str] = []
        if shared_files:
            flags.append("shared_target_files")
        if shared_symbols:
            flags.append("shared_target_symbols")
        if same_subsystem:
            flags.append("same_subsystem")
        if same_archetype:
            flags.append("same_archetype")
        if same_api_pattern:
            flags.append("same_api_pattern")

        overlaps.append(
            PairwiseOverlap(
                slug_a=a.slug,
                slug_b=b.slug,
                file_jaccard=jaccard,
                shared_files=shared_files,
                shared_symbols=shared_symbols,
                same_subsystem=same_subsystem,
                same_archetype=same_archetype,
                same_api_pattern=same_api_pattern,
                overlap_flags=flags,
            )
        )
    return overlaps


def _evaluate_combination(
    combo: tuple[FeatureCandidate, ...],
    overlap_lookup: dict[tuple[str, str], PairwiseOverlap],
    *,
    min_subsystems: int,
    min_archetypes: int,
    max_file_jaccard: float,
) -> SelectionSetScore:
    slugs = sorted(c.slug for c in combo)
    subsystems = sorted({c.subsystem for c in combo})
    archetypes = sorted({c.archetype for c in combo})
    api_patterns = sorted({c.api_surface_pattern for c in combo})

    jaccards: list[float] = []
    symbol_overlaps = 0
    for a, b in itertools.combinations(combo, 2):
        pair = overlap_lookup.get((a.slug, b.slug)) or overlap_lookup[(b.slug, a.slug)]
        jaccards.append(pair.file_jaccard)
        symbol_overlaps += len(pair.shared_symbols)

    max_jaccard = max(jaccards) if jaccards else 0.0
    mean_jaccard = round(sum(jaccards) / len(jaccards), 4) if jaccards else 0.0
    diff_counts: dict[str, int] = dict(
        sorted(Counter(str(c.difficulty) for c in combo).items())
    )

    balanced_difficulty = (
        len(combo) < 2
        or (diff_counts.get("medium", 0) >= 1 and diff_counts.get("hard", 0) >= 1)
    )
    satisfies = (
        len(subsystems) >= min_subsystems
        and len(archetypes) >= min_archetypes
        and len(api_patterns) >= min_archetypes
        and symbol_overlaps == 0
        and max_jaccard <= max_file_jaccard
        and balanced_difficulty
    )

    score = (
        len(subsystems) * 3.0
        + len(archetypes) * 2.5
        + len(api_patterns) * 2.0
        - max_jaccard * 5.0
        - mean_jaccard * 2.0
        - symbol_overlaps * 10.0
        + (1.0 if balanced_difficulty else 0.0)
    )

    return SelectionSetScore(
        selected_slugs=slugs,
        distinct_subsystems=subsystems,
        distinct_archetypes=archetypes,
        distinct_api_patterns=api_patterns,
        max_pairwise_file_jaccard=round(max_jaccard, 4),
        mean_pairwise_file_jaccard=mean_jaccard,
        total_symbol_overlaps=symbol_overlaps,
        difficulty_mix=diff_counts,
        diversity_score=round(score, 4),
        satisfies_constraints=satisfies,
    )


def select_diverse_subset(
    viable: list[FeatureCandidate],
    *,
    target_count: int = 5,
    min_subsystems: int = 5,
    min_archetypes: int = 4,
    max_file_jaccard: float = 0.35,
) -> tuple[SelectionSetScore | None, int]:
    """Deterministically select the optimal target_count subset maximizing pairwise diversity."""
    if len(viable) < target_count:
        return None, 0

    overlaps = compute_pairwise_overlaps(viable)
    overlap_lookup: dict[tuple[str, str], PairwiseOverlap] = {
        (p.slug_a, p.slug_b): p for p in overlaps
    }

    scored: list[SelectionSetScore] = [
        _evaluate_combination(
            combo,
            overlap_lookup,
            min_subsystems=min_subsystems,
            min_archetypes=min_archetypes,
            max_file_jaccard=max_file_jaccard,
        )
        for combo in itertools.combinations(viable, target_count)
    ]

    valid = [s for s in scored if s.satisfies_constraints]
    pool = valid if valid else scored
    if not pool:
        return None, 0

    best = sorted(
        pool,
        key=lambda s: (-s.diversity_score, tuple(s.selected_slugs)),
    )[0]
    return best, len(valid)


def analyze_diversity(
    evaluated: list[EvaluatedCandidate],
    *,
    target_count: int = 5,
    min_subsystems: int = 5,
    min_archetypes: int = 4,
    max_file_jaccard: float = 0.35,
) -> DiversityReport:
    """Analyze subsystem/archetype distributions, overlaps, and optimal 5-task subset."""
    all_candidates = [e.candidate for e in evaluated]
    viable = [e.candidate for e in evaluated if e.accepted]

    subsystem_counts = dict(sorted(Counter(c.subsystem for c in all_candidates).items()))
    archetype_counts = dict(sorted(Counter(c.archetype for c in all_candidates).items()))
    api_pattern_counts = dict(
        sorted(Counter(c.api_surface_pattern for c in all_candidates).items())
    )

    pairwise = compute_pairwise_overlaps(all_candidates)
    overlapping = [p for p in pairwise if p.overlap_flags]

    recommended, valid_count = select_diverse_subset(
        viable,
        target_count=target_count,
        min_subsystems=min_subsystems,
        min_archetypes=min_archetypes,
        max_file_jaccard=max_file_jaccard,
    )

    summary = (
        f"Combinatorial optimization over C({len(viable)}, {target_count}) subsets: "
        f"hard constraints require >= {min_subsystems} distinct subsystems, "
        f">= {min_archetypes} distinct archetypes & API patterns, "
        "0 overlapping modified symbols, "
        f"max pairwise target-file Jaccard <= {max_file_jaccard}, "
        "and a mixed medium/hard difficulty spread; "
        "scored deterministically with lexicographic tie-break."
    )

    return DiversityReport(
        candidate_count=len(all_candidates),
        viable_count=len(viable),
        subsystem_counts=subsystem_counts,
        archetype_counts=archetype_counts,
        api_pattern_counts=api_pattern_counts,
        pairwise_overlaps=pairwise,
        overlapping_pairs=overlapping,
        recommended_selection=recommended,
        valid_combination_count=valid_count,
        selection_algorithm_summary=summary,
    )
