"""Unit tests for diversity analysis, overlap detection, and 5-task selection."""

from __future__ import annotations

from code_factory.ideation.diversity import (
    analyze_diversity,
    compute_pairwise_overlaps,
    select_diverse_subset,
)
from code_factory.ideation.models import (
    EvaluatedCandidate,
    FeatureCandidate,
    GateDecision,
    NoveltyEvidence,
)


def _cand(
    slug: str,
    subsystem: str,
    archetype: str,
    pattern: str,
    files: list[str],
    symbols: list[str],
    difficulty: str = "medium",
) -> EvaluatedCandidate:
    c = FeatureCandidate(
        slug=slug,
        title=f"Feature {slug}",
        subsystem=subsystem,
        archetype=archetype,
        api_surface_pattern=pattern,
        difficulty=difficulty,  # type: ignore[arg-type]
        summary="Add a net-new capability.",
        rationale="Useful feature.",
        target_files=files,
        target_symbols=symbols,
        new_public_api=[f"api.{slug}"],
        acceptance_criteria=["Criterion 1", "Criterion 2", "Criterion 3"],
        detector_evidence="Verified absent.",
    )
    return EvaluatedCandidate(
        candidate=c,
        bug_fix_gate=GateDecision(passed=True, reasons=[]),
        novelty_evidence=NoveltyEvidence(is_novel=True, justification="Novel."),
        accepted=True,
    )


def test_pairwise_overlaps_identifies_file_jaccard_and_same_axis() -> None:
    items = [
        _cand(
            "a",
            "formatting",
            "help_layout",
            "pat_a",
            ["src/click/formatting.py", "src/click/core.py"],
            ["click.formatting.A"],
        ),
        _cand(
            "b",
            "formatting",
            "help_layout",
            "pat_b",
            ["src/click/formatting.py"],
            ["click.formatting.B"],
        ),
    ]
    overlaps = compute_pairwise_overlaps([i.candidate for i in items])
    assert len(overlaps) == 1
    p = overlaps[0]
    assert p.file_jaccard == 0.5
    assert p.shared_files == ["src/click/formatting.py"]
    assert p.same_subsystem is True
    assert p.same_archetype is True
    assert "shared_target_files" in p.overlap_flags


def test_select_diverse_subset_picks_orthogonal_five_tasks() -> None:
    pool = [
        _cand("f1", "core_runtime", "arch1", "p1", ["src/click/core.py"], ["s1"], "hard"),
        _cand("f2", "core_runtime", "arch2", "p2", ["src/click/core.py"], ["s2"], "medium"),
        _cand("f3", "formatting", "arch3", "p3", ["src/click/formatting.py"], ["s3"], "hard"),
        _cand("f4", "parameter_types", "arch4", "p4", ["src/click/types.py"], ["s4"], "medium"),
        _cand(
            "f5",
            "shell_completion",
            "arch5",
            "p5",
            ["src/click/shell_completion.py"],
            ["s5"],
            "hard",
        ),
        _cand("f6", "testing_harness", "arch6", "p6", ["src/click/testing.py"], ["s6"], "medium"),
    ]
    report = analyze_diversity(pool)
    assert report.candidate_count == 6
    assert report.viable_count == 6
    assert report.recommended_selection is not None
    rec = report.recommended_selection
    assert rec.satisfies_constraints is True
    assert len(rec.selected_slugs) == 5
    assert len(rec.distinct_subsystems) == 5
    assert rec.max_pairwise_file_jaccard == 0.0
    assert rec.total_symbol_overlaps == 0
    assert len(report.overlapping_pairs) == 1


def test_select_diverse_subset_returns_none_when_fewer_than_five() -> None:
    pool = [
        _cand("only1", "core_runtime", "arch1", "p1", ["a.py"], ["s1"]).candidate,
        _cand("only2", "formatting", "arch2", "p2", ["b.py"], ["s2"]).candidate,
    ]
    selection, valid_count = select_diverse_subset(pool)
    assert selection is None
    assert valid_count == 0
