"""Phase 4 orchestrator: generate and validate 5 Harbor 0.25.0 packages under output/tasks/."""

from __future__ import annotations

import shutil
from pathlib import Path

from code_factory.adapters.click_adapter import collect_linux_passing_p2p_by_file
from code_factory.config import FactoryPaths, TargetRepoPolicy
from code_factory.git_ops import verify_repository_integrity
from code_factory.packaging.harbor_builder import (
    PackagingError,
    build_task_package,
    compute_upstream_test_checksums,
)
from code_factory.packaging.models import HarborPackagePaths, Phase4ReportData
from code_factory.packaging.schema_validator import validate_phase4_output
from code_factory.synthesis.models import Phase3ReportData


def load_verified_phase3_report(phase3_report_path: Path) -> Phase3ReportData:
    """Load Phase 3 report JSON and verify Stage C passed on all 5 tasks."""
    if not phase3_report_path.is_file():
        raise PackagingError(
            f"Missing Phase 3 report at {phase3_report_path}; run Phase 3 before Phase 4."
        )
    report = Phase3ReportData.model_validate_json(
        phase3_report_path.read_text(encoding="utf-8")
    )
    if not report.all_passed or len(report.tasks) != 5:
        raise PackagingError(
            f"Phase 3 report at {phase3_report_path} did not pass all 5 tasks cleanly."
        )
    return report


def run_phase4_packaging(
    paths: FactoryPaths | None = None,
    policy: TargetRepoPolicy | None = None,
    *,
    phase3_report_path: Path | None = None,
    output_tasks_dir: Path | None = None,
    validation_report_path: Path | None = None,
    build_docker: bool = True,
    clean_existing_tasks: bool = True,
    linux_passing_by_file: dict[str, list[str]] | None = None,
) -> Phase4ReportData:
    """Build all 5 Harbor 0.25.0 task packages and run complete Phase 4 verification gates."""
    resolved_paths = paths or FactoryPaths.from_root()
    resolved_policy = policy or TargetRepoPolicy()

    integrity = verify_repository_integrity(resolved_paths.repo_dir, resolved_policy)
    p3_path = phase3_report_path or (
        resolved_paths.workspace_dir / "phase3_artifacts" / "phase3_report.json"
    )
    phase3_report = load_verified_phase3_report(p3_path)
    if phase3_report.base_commit != integrity.head_commit:
        raise PackagingError(
            f"Phase 3 commit {phase3_report.base_commit} mismatches repo HEAD "
            f"{integrity.head_commit}."
        )

    tasks_root = output_tasks_dir or (resolved_paths.root_dir / "output" / "tasks")
    if clean_existing_tasks and tasks_root.exists():
        for child in tasks_root.iterdir():
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
    tasks_root.mkdir(parents=True, exist_ok=True)

    upstream_checksums = compute_upstream_test_checksums(
        resolved_paths.repo_dir, integrity.head_commit
    )

    if linux_passing_by_file is None:
        all_p2p_files = sorted(
            {
                rel_file
                for task in phase3_report.tasks
                for rel_file in task.tests.relevant_pass_to_pass_files
            }
        )
        resolved_p2p_by_file = collect_linux_passing_p2p_by_file(
            resolved_paths, integrity.head_commit, all_p2p_files
        )
    else:
        resolved_p2p_by_file = linux_passing_by_file

    built_packages: list[HarborPackagePaths] = []
    for task_result in phase3_report.tasks:
        pkg = build_task_package(
            task_result,
            resolved_paths,
            repo_url=phase3_report.repo_url,
            output_tasks_dir=tasks_root,
            upstream_checksums=upstream_checksums,
            linux_passing_by_file=resolved_p2p_by_file,
            require_stage_c_pass=True,
        )
        built_packages.append(pkg)

    report = validate_phase4_output(
        tasks_root,
        phase3_report,
        resolved_paths,
        built_packages,
        expected_p2p_ids_by_file=resolved_p2p_by_file,
        build_docker=build_docker,
    )

    out_report_path = validation_report_path or (
        resolved_paths.workspace_dir / "phase4_validation.json"
    )
    out_report_path.parent.mkdir(parents=True, exist_ok=True)
    out_report_path.write_text(
        report.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )
    return report
