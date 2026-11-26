"""Phase 5 orchestrator: sequential NOP & Oracle Harbor runs across all 5 packages."""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import Literal

from code_factory.adapters.click_adapter import collect_linux_passing_p2p_by_file
from code_factory.config import FactoryPaths, TargetRepoPolicy
from code_factory.git_ops import verify_repository_integrity
from code_factory.packaging.models import HarborPackagePaths
from code_factory.packaging.schema_validator import validate_phase4_output
from code_factory.phase4_runner import load_verified_phase3_report
from code_factory.validation.evidence import write_phase5_evidence
from code_factory.validation.harbor_runner import (
    execute_harbor_run,
    get_harbor_version,
    parse_harbor_run_artifacts,
)
from code_factory.validation.models import (
    HarborRunAttempt,
    Phase5ReportData,
    Phase5TaskSummary,
)


def _package_paths_for_slug(tasks_root: Path, slug: str, test_filename: str) -> HarborPackagePaths:
    tdir = tasks_root / slug
    return HarborPackagePaths(
        slug=slug,
        task_dir=tdir,
        instruction_path=tdir / "instruction.md",
        task_toml_path=tdir / "task.toml",
        agent_dockerfile_path=tdir / "environment" / "Dockerfile",
        solve_sh_path=tdir / "solution" / "solve.sh",
        solution_patch_path=tdir / "solution" / "solution.patch",
        verifier_dockerfile_path=tdir / "tests" / "Dockerfile",
        test_sh_path=tdir / "tests" / "test.sh",
        grade_py_path=tdir / "tests" / "grade.py",
        fail_to_pass_path=tdir / "tests" / "fail_to_pass.json",
        pass_to_pass_path=tdir / "tests" / "pass_to_pass.json",
        upstream_checksums_path=tdir / "tests" / "upstream_checksums.json",
        feature_test_path=tdir / "tests" / "feature_tests" / test_filename,
    )


def _next_unique_run_dir(base_dir: Path) -> Path:
    if not base_dir.exists() or not any(base_dir.iterdir()):
        return base_dir
    index = 2
    while True:
        candidate = base_dir.parent / f"{base_dir.name}_r{index}"
        if not candidate.exists():
            return candidate
        index += 1


def _parse_existing_dir(
    *, task_dir: Path, slug: str, mode: Literal["nop", "oracle"], run_dir: Path
) -> HarborRunAttempt | None:
    if not run_dir.is_dir() or not any(run_dir.iterdir()):
        return None
    cmd = (
        f"harbor run -p {shlex.quote(str(task_dir))} -a {mode} -k 1 "
        f"-o {shlex.quote(str(run_dir))} --no-delete -y"
    )
    return parse_harbor_run_artifacts(
        slug=slug,
        mode=mode,
        command=cmd,
        output_dir=run_dir,
        harbor_exit_code=0,
    )


def _run_or_reuse_mode(
    *,
    task_dir: Path,
    slug: str,
    task_index: int,
    mode: Literal["nop", "oracle"],
    runs_root: Path,
    reuse_existing_passed: bool,
    failed_attempts: list[HarborRunAttempt],
) -> HarborRunAttempt:
    """Execute Harbor run into compact MAX_PATH-safe directory, preserving prior failures."""
    compact_base = runs_root / f"t{task_index}-{mode}"
    legacy_dir = runs_root / slug / mode
    candidate_dirs = [
        legacy_dir,
        compact_base,
        *sorted(runs_root.glob(f"t{task_index}-{mode}_r*")),
    ]

    reusable_pass: HarborRunAttempt | None = None
    for cand in candidate_dirs:
        parsed = _parse_existing_dir(
            task_dir=task_dir, slug=slug, mode=mode, run_dir=cand
        )
        if parsed is None:
            continue
        if not parsed.passed:
            failed_attempts.append(parsed)
        elif reuse_existing_passed and reusable_pass is None:
            reusable_pass = parsed

    if reusable_pass is not None:
        return reusable_pass

    target_dir = _next_unique_run_dir(compact_base)
    attempt = execute_harbor_run(
        task_dir=task_dir, slug=slug, mode=mode, output_dir=target_dir
    )
    if not attempt.passed:
        failed_attempts.append(attempt)
    return attempt


def run_phase5_validation(
    paths: FactoryPaths | None = None,
    policy: TargetRepoPolicy | None = None,
    *,
    phase3_report_path: Path | None = None,
    tasks_root: Path | None = None,
    harbor_runs_root: Path | None = None,
    evidence_root: Path | None = None,
    slug_filter: list[str] | None = None,
    reuse_existing_passed: bool = False,
) -> tuple[Phase5ReportData, Path, Path]:
    """Execute sequential Harbor NOP and Oracle validations for the 5 generated packages."""
    resolved_paths = paths or FactoryPaths.from_root()
    resolved_policy = policy or TargetRepoPolicy()

    integrity = verify_repository_integrity(resolved_paths.repo_dir, resolved_policy)
    p3_path = phase3_report_path or (
        resolved_paths.workspace_dir / "phase3_artifacts" / "phase3_report.json"
    )
    phase3_report = load_verified_phase3_report(p3_path)

    resolved_tasks_root = tasks_root or (resolved_paths.root_dir / "output" / "tasks")
    resolved_runs_root = harbor_runs_root or (resolved_paths.root_dir / "output" / "harbor_runs")
    resolved_evidence_root = evidence_root or (resolved_paths.root_dir / "output" / "evidence")

    harbor_ver = get_harbor_version()
    slug_order = {
        task.specification.slug: idx
        for idx, task in enumerate(phase3_report.tasks, start=1)
    }
    selected_tasks = [
        task
        for task in phase3_report.tasks
        if slug_filter is None or task.specification.slug in slug_filter
    ]
    if not selected_tasks:
        raise RuntimeError(f"No matching tasks selected for filter={slug_filter!r}.")

    task_summaries: list[Phase5TaskSummary] = []
    failed_attempts: list[HarborRunAttempt] = []

    for task in selected_tasks:
        slug = task.specification.slug
        tdir = resolved_tasks_root / slug
        task_idx = slug_order[slug]

        nop_attempt = _run_or_reuse_mode(
            task_dir=tdir,
            slug=slug,
            task_index=task_idx,
            mode="nop",
            runs_root=resolved_runs_root,
            reuse_existing_passed=reuse_existing_passed,
            failed_attempts=failed_attempts,
        )
        oracle_attempt = _run_or_reuse_mode(
            task_dir=tdir,
            slug=slug,
            task_index=task_idx,
            mode="oracle",
            runs_root=resolved_runs_root,
            reuse_existing_passed=reuse_existing_passed,
            failed_attempts=failed_attempts,
        )

        task_summaries.append(
            Phase5TaskSummary(
                slug=slug,
                task_dir=str(tdir),
                nop_run=nop_attempt,
                oracle_run=oracle_attempt,
                passed=(nop_attempt.passed and oracle_attempt.passed),
            )
        )

    # Final package-integrity, harbor-lint, manifest, patch, and repo-cleanliness verification
    built_pkgs = [
        _package_paths_for_slug(
            resolved_tasks_root, task.specification.slug, task.tests.test_filename
        )
        for task in phase3_report.tasks
    ]
    all_p2p_files = sorted(
        {
            rel_file
            for task in phase3_report.tasks
            for rel_file in task.tests.relevant_pass_to_pass_files
        }
    )
    linux_p2p_by_file = collect_linux_passing_p2p_by_file(
        resolved_paths, integrity.head_commit, all_p2p_files
    )
    post_check = validate_phase4_output(
        resolved_tasks_root,
        phase3_report,
        resolved_paths,
        built_pkgs,
        expected_p2p_ids_by_file=linux_p2p_by_file,
        build_docker=False,
    )

    all_lint_clean = all(
        v.harbor_lint_exit_code == 0 and not v.harbor_lint_findings
        for v in post_check.validations
    )
    all_manifests_patches = all(
        v.manifests_valid_and_disjoint
        and v.manifests_complete
        and v.patch_applies_to_fresh_base
        for v in post_check.validations
    )

    all_nop_zero = len(task_summaries) == 5 and all(
        s.nop_run.passed and s.nop_run.actual_reward == 0.0 for s in task_summaries
    )
    all_oracle_one = len(task_summaries) == 5 and all(
        s.oracle_run.passed and s.oracle_run.actual_reward == 1.0 for s in task_summaries
    )
    final_passed = (
        all_nop_zero
        and all_oracle_one
        and post_check.exact_five_task_dirs
        and all_lint_clean
        and all_manifests_patches
        and post_check.click_repo_clean
        and post_check.all_passed
    )

    report = Phase5ReportData(
        repo_url=phase3_report.repo_url,
        base_commit=integrity.head_commit,
        harbor_version=harbor_ver,
        task_root=str(resolved_tasks_root),
        harbor_runs_root=str(resolved_runs_root),
        evidence_root=str(resolved_evidence_root),
        tasks=task_summaries,
        failed_attempts=failed_attempts,
        exact_five_packages_intact=post_check.exact_five_task_dirs,
        all_harbor_lint_clean=all_lint_clean,
        all_manifests_and_patches_intact=all_manifests_patches,
        click_repo_clean=post_check.click_repo_clean,
        click_head_commit=post_check.click_head_commit,
        all_passed=final_passed,
    )
    json_path, md_path = write_phase5_evidence(report)
    return report, json_path, md_path
