"""Phase 2 end-to-end deterministic analysis, discovery, and report generation."""

from __future__ import annotations

from pathlib import Path

from code_factory.analyzer.repo_analyzer import analyze_repository
from code_factory.analyzer.test_analyzer import analyze_test_suite
from code_factory.config import FactoryPaths, TargetRepoPolicy
from code_factory.git_ops import assert_clean_worktree
from code_factory.ideation.discovery import discover_and_evaluate
from code_factory.ideation.diversity import analyze_diversity
from code_factory.ideation.models import Phase2ReportData


def run_phase2_analysis(
    paths: FactoryPaths | None = None,
    policy: TargetRepoPolicy | None = None,
    *,
    collect_nodes: bool = True,
    write_artifacts: bool = True,
    output_dir: Path | None = None,
) -> Phase2ReportData:
    """Execute deterministic Phase 2 repository analysis, discovery, and diversity scoring."""
    resolved_paths = paths or FactoryPaths.from_root()
    resolved_policy = policy or TargetRepoPolicy()

    test_inventory = analyze_test_suite(resolved_paths, collect_nodes=collect_nodes)
    profile = analyze_repository(resolved_paths, resolved_policy, test_inventory)
    evaluated = discover_and_evaluate(profile, resolved_paths.repo_dir)
    diversity = analyze_diversity(evaluated)
    assert_clean_worktree(resolved_paths.repo_dir)

    report = Phase2ReportData(
        repo_profile=profile,
        evaluated_candidates=evaluated,
        diversity=diversity,
    )

    if write_artifacts:
        target_out = output_dir or resolved_paths.analysis_output_dir
        target_out.mkdir(parents=True, exist_ok=True)
        (target_out / "repo_profile.json").write_text(
            profile.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        (target_out / "candidates_evaluated.json").write_text(
            report.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        (target_out / "diversity_report.json").write_text(
            diversity.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )

    return report


def render_analysis_markdown(report: Phase2ReportData) -> str:
    """Render docs/REPOSITORY_ANALYSIS_REPORT.md deterministically from Phase2ReportData."""
    p = report.repo_profile
    d = report.diversity
    tags = ", ".join(p.integrity.checked_out_tags)
    allowed_str = ", ".join(p.invariants.allowed_top_level_imports)
    win_allowed_str = ", ".join(p.invariants.win_allowed_top_level_imports)
    deprecated_str = ", ".join(p.invariants.deprecated_lazy_exports)
    info_targets_str = ", ".join(p.invariants.info_dict_targets)

    lines: list[str] = [
        "# Repository Analysis & Feature Discovery Report (`pallets/click` `8.5.1`)",
        "",
        (
            "Generated deterministically by `code_factory.phase2_runner` "
            "without LLM calls or task generation."
        ),
        "",
        "## 1. Analyzed Repository & Integrity Verification",
        "",
        f"- **Repository URL**: `{p.repo_url}`",
        f"- **Checked-out Path**: `{p.integrity.repo_path}`",
        f"- **Checked-out Tag(s)**: `{tags}`",
        f"- **Full Base Commit SHA**: `{p.integrity.head_commit}`",
        (
            f"- **Working Tree Clean**: `{p.integrity.is_clean}` "
            f"(`dirty_entries={p.integrity.dirty_entries}`)"
        ),
        (
            f"- **Python Requirement**: `{p.pyproject.requires_python}` "
            f"(Build backend: `{p.pyproject.build_backend}`, version `{p.pyproject.version}`)"
        ),
        f"- **Runtime Dependencies**: `{len(p.pyproject.dependencies)}` (stdlib-only package)",
        (
            f"- **Pytest Policy**: `testpaths={p.pyproject.pytest_testpaths}`, "
            f"`filterwarnings={p.pyproject.pytest_filterwarnings}`, "
            f"`addopts={p.pyproject.pytest_addopts!r}`"
        ),
        (
            f"- **Static Quality Policy**: `mypy strict={p.pyproject.mypy_strict}`, "
            f"`ruff select={p.pyproject.ruff_select}`"
        ),
        "",
        "## 2. Source-Module Inventory (`src/click/*.py`)",
        "",
        f"Total Python source modules analyzed: **{len(p.modules)}**.",
        "",
        (
            "| Module | Subsystem | Lines | Classes | Top-Level Functions | "
            "Top-Level Stdlib Imports | Deferred Stdlib Imports |"
        ),
        "|---|---|---:|---:|---:|---|---|",
    ]

    for mod in p.modules:
        top_ext = ", ".join(mod.external_stdlib_imports_top_level) or "—"
        def_ext = ", ".join(mod.external_stdlib_imports_deferred) or "—"
        lines.append(
            f"| `{mod.module_name}` | `{mod.subsystem}` | {mod.line_count} | "
            f"{len(mod.classes)} | {len(mod.functions)} | `{top_ext}` | `{def_ext}` |"
        )

    lines.extend(
        [
            "",
            "## 3. Public API, Subsystem Boundaries & Upstream Invariants",
            "",
            (
                "- **Top-level re-exports in `click/__init__.py`**: "
                f"**{len(p.invariants.root_reexports)}** symbols"
            ),
            f"- **Deprecated lazy `__getattr__` exports**: `{deprecated_str}`",
            (
                "- **Strict `test_imports.py` `ALLOWED_IMPORTS` (cross-platform)**: "
                f"`{len(p.invariants.allowed_top_level_imports)}` stdlib modules (`{allowed_str}`)"
            ),
            f"- **Windows-only extra allowed imports**: `{win_allowed_str}`",
            f"- **Key `test_info_dict.py` protected objects**: `{info_targets_str}`",
            "",
            "### Subsystems & Inter-Subsystem Dependencies",
            "",
            (
                "| Subsystem | Modules | Internal Dependencies | "
                "Internal Dependents | Exported Symbols Count |"
            ),
            "|---|---|---|---|---:|",
        ]
    )

    for sub in p.subsystems:
        mods = ", ".join(f"`{m}`" for m in sub.modules)
        deps = ", ".join(sub.internal_dependencies) or "—"
        rev = ", ".join(sub.internal_dependents) or "—"
        lines.append(
            f"| `{sub.name}` | {mods} | {deps} | {rev} | {len(sub.exported_symbols)} |"
        )

    lines.extend(
        [
            "",
            "## 4. Test-Suite Inventory (`tests/`)",
            "",
            (
                f"- **Total `.py` files under `tests/`**: `{p.tests.total_files}` "
                f"(`{p.tests.pytest_files}` pytest test modules, `1` `conftest.py`, "
                f"`{p.tests.typing_files}` typing fixtures under `tests/typing/`)"
            ),
            f"- **Collection command**: `{p.tests.collection_command}`",
            f"- **Total collected test items**: `{p.tests.collected_total}`",
            (
                "- **Default selected test items (`-m 'not stress'`)**: "
                f"`{p.tests.selected_default_count}`"
            ),
            (
                "- **Default deselected test items (`stress`)**: "
                f"`{p.tests.deselected_default_count}`"
            ),
            "",
            "| Subsystem | Mapped Pytest Files | Default Selected Test Node Count |",
            "|---|---:|---:|",
        ]
    )

    for sub_name, files in p.tests.test_files_by_subsystem.items():
        node_cnt = p.tests.coverage_by_subsystem.get(sub_name, 0)
        lines.append(f"| `{sub_name}` | {len(files)} | {node_cnt} |")

    lines.extend(
        [
            "",
            "## 5. Candidate Feature Proposals & Novelty Evidence",
            "",
            f"Discovered and evaluated **{len(report.evaluated_candidates)}** feature proposals "
            f"(accepted: **{d.viable_count}**).",
            "",
        ]
    )

    for idx, item in enumerate(report.evaluated_candidates, start=1):
        c = item.candidate
        ev = item.novelty_evidence
        status = "ACCEPTED" if item.accepted else "REJECTED"
        files_md = ", ".join(f"`{f}`" for f in c.target_files)
        api_md = ", ".join(f"`{a}`" for a in c.new_public_api)
        lines.extend(
            [
                f"### {idx}. `{c.slug}` — {c.title} [{status}]",
                "",
                (
                    f"- **Subsystem**: `{c.subsystem}` | **Archetype**: `{c.archetype}` | "
                    f"**API Pattern**: `{c.api_surface_pattern}` | "
                    f"**Difficulty**: `{c.difficulty}`"
                ),
                f"- **Target Files**: {files_md}",
                f"- **Proposed New Public API**: {api_md}",
                f"- **Summary**: {c.summary}",
                f"- **AST Detector Evidence**: `{c.detector_evidence}`",
                f"- **Bug-Fix Gate Passed**: `{item.bug_fix_gate.passed}`",
                f"- **Novelty Proof**: {ev.justification}",
                (
                    f"  - Checked symbols: `{ev.checked_symbols}` "
                    f"(existing hits: `{ev.existing_symbol_hits}`)"
                ),
                (
                    f"  - Checked params: `{ev.checked_parameters}` "
                    f"(existing hits: `{ev.existing_parameter_hits}`)"
                ),
                (
                    f"  - Checked source terms: `{ev.checked_source_terms}` "
                    f"(hits: `{ev.source_term_hits}`)"
                ),
                f"  - CHANGES.md hits: `{ev.changes_term_hits}`",
                "",
            ]
        )

    lines.extend(
        [
            "## 6. Diversity & Overlap Analysis",
            "",
            f"- **Selection Strategy**: {d.selection_algorithm_summary}",
            (
                "- **Valid 5-task combinations satisfying all constraints**: "
                f"`{d.valid_combination_count}`"
            ),
            "",
            "### Overlapping Candidate Pairs Detected",
            "",
            "| Candidate A | Candidate B | File Jaccard | Shared Files | Overlap Reasons |",
            "|---|---|---:|---|---|",
        ]
    )

    for pair in d.overlapping_pairs:
        sfiles = ", ".join(f"`{f}`" for f in pair.shared_files) or "—"
        flags = ", ".join(f"`{fl}`" for fl in pair.overlap_flags)
        lines.append(
            f"| `{pair.slug_a}` | `{pair.slug_b}` | {pair.file_jaccard:.4f} | "
            f"{sfiles} | {flags} |"
        )

    if d.recommended_selection is not None:
        rec = d.recommended_selection
        slugs_md = ", ".join(f"`{s}`" for s in rec.selected_slugs)
        subs_str = ", ".join(rec.distinct_subsystems)
        arch_str = ", ".join(rec.distinct_archetypes)
        pat_str = ", ".join(rec.distinct_api_patterns)
        lines.extend(
            [
                "",
                "### Top-Ranked Diverse 5-Task Candidate Set (For Phase 3 Selection)",
                "",
                f"- **Selected Slugs**: {slugs_md}",
                f"- **Distinct Subsystems ({len(rec.distinct_subsystems)})**: `{subs_str}`",
                f"- **Distinct Archetypes ({len(rec.distinct_archetypes)})**: `{arch_str}`",
                f"- **Distinct API Patterns ({len(rec.distinct_api_patterns)})**: `{pat_str}`",
                (
                    f"- **Max Pairwise File Jaccard**: `{rec.max_pairwise_file_jaccard:.4f}` "
                    f"(mean `{rec.mean_pairwise_file_jaccard:.4f}`)"
                ),
                f"- **Total Symbol Overlaps**: `{rec.total_symbol_overlaps}`",
                (
                    f"- **Difficulty Mix**: `{rec.difficulty_mix}` | "
                    f"**Diversity Score**: `{rec.diversity_score}` | "
                    f"**Satisfies Constraints**: `{rec.satisfies_constraints}`"
                ),
            ]
        )

    lines.extend(
        [
            "",
            "## 7. Known Limitations",
            "",
            (
                "1. **Windows host collection platform skew**: Running `pytest --collect-only` "
                "on `win32` preserves all `2,459` default-selected node IDs (and `31,000` "
                "deselected `stress` items), whereas Linux containers execute the `107` "
                "platform-skipped POSIX/TTY tests during runtime execution."
            ),
            (
                "2. **Static AST & keyword novelty scope**: Novelty verification checks "
                "`src/click/*.py` AST symbols, method/function parameter signatures, exact "
                "identifier terms, and `CHANGES.md` at `base_commit`; it cannot guarantee "
                "absence of unmerged upstream PRs or third-party `click-contrib` packages."
            ),
            (
                "3. **Dynamic `@argument` / `@option` forwarding**: Decorators forward "
                "`**attrs` to `Option`/`Argument`, so AST parameter inspection targets "
                "`Option.__init__`, `Parameter.__init__`, `Command.__init__`, and "
                "`ProgressBar.__init__` where kwargs are formally declared."
            ),
            (
                "4. **LLM synthesis intentionally excluded**: Per Phase 2 restrictions, no "
                "LLM reasoning, reference patches (`solution.patch`), feature tests, or "
                "Harbor task packages were generated."
            ),
            "",
        ]
    )
    return "\n".join(lines)
