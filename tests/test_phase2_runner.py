"""Integration test for Phase 2 runner and Markdown report rendering."""

from __future__ import annotations

from pathlib import Path

from code_factory.config import DEFAULT_BASE_COMMIT, FactoryPaths
from code_factory.git_ops import get_working_tree_status
from code_factory.phase2_runner import render_analysis_markdown, run_phase2_analysis


def test_phase2_runner_end_to_end_preserves_clean_click_repo(tmp_path: Path) -> None:
    paths = FactoryPaths.from_root()
    out_dir = tmp_path / "phase2_out"
    report = run_phase2_analysis(
        paths,
        collect_nodes=True,
        write_artifacts=True,
        output_dir=out_dir,
    )

    assert report.repo_profile.integrity.head_commit == DEFAULT_BASE_COMMIT
    assert len(report.repo_profile.modules) == 17
    assert report.repo_profile.tests.collected_total == 33459
    assert report.repo_profile.tests.selected_default_count == 2459
    assert report.diversity.viable_count > 5
    assert report.diversity.recommended_selection is not None
    assert report.diversity.recommended_selection.satisfies_constraints is True

    assert (out_dir / "repo_profile.json").is_file()
    assert (out_dir / "candidates_evaluated.json").is_file()
    assert (out_dir / "diversity_report.json").is_file()

    md = render_analysis_markdown(report)
    assert DEFAULT_BASE_COMMIT in md
    assert "## 5. Candidate Feature Proposals & Novelty Evidence" in md
    assert "## 6. Diversity & Overlap Analysis" in md

    assert get_working_tree_status(paths.repo_dir) == []
