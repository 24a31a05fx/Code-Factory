"""Phase 5 machine-readable JSON and Markdown validation report writers."""

from __future__ import annotations

from pathlib import Path

from code_factory.validation.models import Phase5ReportData


def render_phase5_markdown(report: Phase5ReportData) -> str:
    """Render output/evidence/PHASE5_VALIDATION_REPORT.md cleanly from verified data."""
    status = "PASS" if report.all_passed else "FAIL"
    lines: list[str] = [
        "# Phase 5 Validation Report — Live Harbor `nop` & `oracle` Trials",
        "",
        f"- **Phase 5 Status**: **{status}**",
        f"- **Target Repository**: `{report.repo_url}`",
        f"- **Pinned Base Commit**: `{report.base_commit}`",
        f"- **Harbor Version**: `{report.harbor_version}`",
        f"- **Task Root**: `{report.task_root}`",
        f"- **Harbor Run Root**: `{report.harbor_runs_root}`",
        "",
        "## 1. Per-Task NOP vs. Oracle Validation Matrix",
        "",
        (
            "| Task Slug | NOP Exit | NOP Reward | NOP Feature (P/F) | "
            "NOP Regression (P/F) | Oracle Exit | Oracle Reward | "
            "Oracle Feature (P/F) | Oracle Regression (P/F) | Result |"
        ),
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]

    for item in report.tasks:
        nop = item.nop_run
        orc = item.oracle_run
        nop_r = "null" if nop.actual_reward is None else f"{nop.actual_reward:.1f}"
        orc_r = "null" if orc.actual_reward is None else f"{orc.actual_reward:.1f}"
        row_res = "PASS" if item.passed else "FAIL"
        lines.append(
            f"| `{item.slug}` | `{nop.harbor_exit_code}` | `{nop_r}` | "
            f"`{nop.f2p_passed}/{nop.f2p_failed}` | `{nop.p2p_passed}/{nop.p2p_failed}` | "
            f"`{orc.harbor_exit_code}` | `{orc_r}` | "
            f"`{orc.f2p_passed}/{orc.f2p_failed}` | `{orc.p2p_passed}/{orc.p2p_failed}` | "
            f"**{row_res}** |"
        )

    lines.extend(["", "## 2. Exact Executed Commands & Artifact Paths", ""])
    for item in report.tasks:
        lines.append(f"### `{item.slug}`")
        lines.append("")
        for run in (item.nop_run, item.oracle_run):
            reward_str = "null" if run.actual_reward is None else f"{run.actual_reward:.1f}"
            lines.extend(
                [
                    f"- **Mode `{run.mode}`**: `passed={run.passed}`, "
                    f"`exit_code={run.harbor_exit_code}`, `reward={reward_str}`, "
                    f"`exception={run.exception_type}`, "
                    f"`upstream_ok={run.upstream_integrity_ok}`",
                    f"  - Command: `{run.command}`",
                    f"  - Run Output Dir: `{run.output_dir}`",
                    f"  - Trial Result: `{run.trial_result_path}`",
                    f"  - Test Breakdown: `{run.test_breakdown_path}`",
                    f"  - Reward File: `{run.reward_file_path}`",
                ]
            )
            if run.notes:
                lines.append(f"  - Notes: `{'; '.join(run.notes)}`")
        lines.append("")

    if report.failed_attempts:
        lines.extend(["## 3. Failed Attempts Preserved Before Reruns", ""])
        for attempt in report.failed_attempts:
            lines.append(
                f"- `{attempt.slug}` (`{attempt.mode}`): dir=`{attempt.output_dir}`, "
                f"exit=`{attempt.harbor_exit_code}`, reward=`{attempt.actual_reward}`, "
                f"notes=`{attempt.notes}`"
            )
        lines.append("")

    lines.extend(
        [
            "## 4. Final Repository & Package Integrity Checks",
            "",
            f"- **Exact 5 Task Directories Intact**: `{report.exact_five_packages_intact}`",
            f"- **All 5 `harbor lint` Checks Clean (`0` findings)**: "
            f"`{report.all_harbor_lint_clean}`",
            f"- **All Manifests & Fresh-Base Patches Intact**: "
            f"`{report.all_manifests_and_patches_intact}`",
            f"- **Click Working Tree Clean**: `{report.click_repo_clean}` "
            f"(`HEAD={report.click_head_commit}`)",
            "",
        ]
    )
    return "\n".join(lines)


def write_phase5_evidence(report: Phase5ReportData) -> tuple[Path, Path]:
    """Persist machine-readable JSON and Markdown evidence under output/evidence/."""
    evidence_dir = Path(report.evidence_root)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    json_path = evidence_dir / "phase5_validation.json"
    md_path = evidence_dir / "PHASE5_VALIDATION_REPORT.md"

    json_path.write_text(
        report.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    md_path.write_text(
        render_phase5_markdown(report), encoding="utf-8", newline="\n"
    )
    return json_path, md_path
