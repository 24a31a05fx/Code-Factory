"""Unit tests for deterministic Click feature discovery, bug-fix gate, and novelty."""

from __future__ import annotations

from functools import lru_cache

from code_factory.analyzer.models import RepoProfile, TestInventory
from code_factory.analyzer.repo_analyzer import analyze_repository
from code_factory.config import FactoryPaths, TargetRepoPolicy
from code_factory.ideation.discovery import (
    discover_and_evaluate,
    discover_feature_candidates,
    evaluate_bug_fix_gate,
    verify_candidate_novelty,
)
from code_factory.ideation.models import FeatureCandidate, NoveltyProbe


@lru_cache(maxsize=1)
def _live_profile() -> RepoProfile:
    paths = FactoryPaths.from_root()
    stub_inventory = TestInventory(
        total_files=0,
        pytest_files=0,
        typing_files=0,
        test_files=[],
        collected_total=0,
        selected_default_count=0,
        deselected_default_count=0,
        selected_node_ids=[],
        collection_command="cached_test_stub",
    )
    return analyze_repository(paths, TargetRepoPolicy(), stub_inventory)


def _sample_candidate(**overrides: object) -> FeatureCandidate:
    base = FeatureCandidate(
        slug="sample-feature",
        title="Add structured sample helper",
        subsystem="formatting",
        archetype="help_formatting_and_layout",
        api_surface_pattern="formatter_extension",
        difficulty="medium",
        summary="Introduce a structured helper method on HelpFormatter.",
        rationale="Improves formatting ergonomics without altering existing methods.",
        target_files=["src/click/formatting.py"],
        target_symbols=["click.formatting.HelpFormatter.write_sample"],
        new_public_api=["HelpFormatter.write_sample()"],
        acceptance_criteria=[
            "Formats sample rows cleanly.",
            "Respects indent_increment.",
            "Preserves existing formatting output.",
        ],
        probe=NoveltyProbe(
            symbol_checks=["HelpFormatter.write_sample"],
            source_terms=["write_sample"],
            changes_terms=["write_sample"],
        ),
        detector_evidence="HelpFormatter lacks write_sample.",
    )
    return base.model_copy(update=overrides)


def test_bug_fix_gate_rejects_disallowed_proposals() -> None:
    bug_fix_flag = _sample_candidate(is_bug_fix=True)
    assert evaluate_bug_fix_gate(bug_fix_flag).passed is False

    regression_kind = _sample_candidate(proposal_kind="regression_fix")
    assert evaluate_bug_fix_gate(regression_kind).passed is False

    crash_text = _sample_candidate(
        title="Prevent crash when help output wraps unicode",
        summary="Fix crash on narrow terminals.",
    )
    assert evaluate_bug_fix_gate(crash_text).passed is False

    refactor_only = _sample_candidate(
        title="Internal refactor-only cleanup of parser helpers"
    )
    assert evaluate_bug_fix_gate(refactor_only).passed is False

    no_api = _sample_candidate(new_public_api=[])
    assert evaluate_bug_fix_gate(no_api).passed is False


def test_novelty_verifier_rejects_existing_click_8_5_features() -> None:
    profile = _live_profile()
    paths = FactoryPaths.from_root()

    existing_powershell = _sample_candidate(
        slug="powershell-completion",
        title="Add PowerShell completion backend",
        subsystem="shell_completion",
        new_public_api=["PowerShellComplete"],
        probe=NoveltyProbe(
            symbol_checks=["PowerShellComplete"],
            source_terms=["PowerShellComplete"],
            changes_terms=["PowerShell"],
        ),
    )
    ev_ps = verify_candidate_novelty(existing_powershell, profile, paths.repo_dir)
    assert ev_ps.is_novel is False
    assert "PowerShellComplete" in ev_ps.existing_symbol_hits
    assert len(ev_ps.source_term_hits) > 0

    existing_param = _sample_candidate(
        slug="argument-help",
        title="Add help parameter to Argument",
        subsystem="core_runtime",
        new_public_api=["Argument(help=...)"],
        probe=NoveltyProbe(
            parameter_checks=[("click.core", "Parameter.__init__", "help")],
        ),
    )
    ev_arg = verify_candidate_novelty(existing_param, profile, paths.repo_dir)
    assert ev_arg.is_novel is False
    assert ev_arg.existing_parameter_hits == ["click.core:Parameter.__init__(help)"]


def test_live_discovery_generates_more_than_five_verified_novel_candidates() -> None:
    profile = _live_profile()
    paths = FactoryPaths.from_root()
    raw = discover_feature_candidates(profile, paths.repo_dir)
    assert len(raw) >= 10

    evaluated = discover_and_evaluate(profile, paths.repo_dir)
    accepted = [item for item in evaluated if item.accepted]
    assert len(accepted) > 5
    for item in accepted:
        assert item.bug_fix_gate.passed is True
        assert item.novelty_evidence.is_novel is True
        assert item.novelty_evidence.existing_symbol_hits == []
        assert item.novelty_evidence.existing_parameter_hits == []
        assert item.novelty_evidence.source_term_hits == []
