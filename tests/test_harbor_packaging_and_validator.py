"""Unit and integration tests for Harbor 0.25.0 packaging, grading, and validation."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from code_factory.config import DEFAULT_BASE_COMMIT, FactoryPaths
from code_factory.git_ops import get_working_tree_status
from code_factory.packaging.harbor_builder import (
    PackagingError,
    build_task_package,
    compute_upstream_test_checksums,
    to_harbor_f2p_node_id,
)
from code_factory.packaging.schema_validator import validate_phase4_output, validate_task_package
from code_factory.phase4_runner import load_verified_phase3_report, run_phase4_packaging


def _passing_p2p_map_from_phase3(phase3_path: Path) -> dict[str, list[str]]:
    report = load_verified_phase3_report(phase3_path)
    by_file: dict[str, list[str]] = {}
    for task in report.tasks:
        for node_id in task.tests.pass_to_pass_ids:
            rel_file = node_id.split("::", 1)[0]
            bucket = by_file.setdefault(rel_file, [])
            if node_id not in bucket:
                bucket.append(node_id)
    return by_file


def test_to_harbor_f2p_node_id_and_refusal_gates(tmp_path: Path) -> None:
    assert (
        to_harbor_f2p_node_id("tests/test_feat.py::test_x", "test_feat.py")
        == "feature_tests/test_feat.py::test_x"
    )
    assert (
        to_harbor_f2p_node_id("feature_tests/test_feat.py::test_x", "test_feat.py")
        == "feature_tests/test_feat.py::test_x"
    )
    with pytest.raises(PackagingError):
        to_harbor_f2p_node_id("tests/other.py::test_x", "test_feat.py")

    paths = FactoryPaths.from_root()
    p3_path = paths.workspace_dir / "phase3_artifacts" / "phase3_report.json"
    report = load_verified_phase3_report(p3_path)
    bad_task = report.tasks[0].model_copy(
        update={"stage_c": report.tasks[0].stage_c.model_copy(update={"passed": False})}
    )
    with pytest.raises(PackagingError, match="Stage C"):
        build_task_package(
            bad_task,
            paths,
            repo_url=report.repo_url,
            output_tasks_dir=tmp_path / "tasks",
        )


def test_phase4_packaging_and_negative_validator_checks(tmp_path: Path) -> None:
    paths = FactoryPaths.from_root()
    p3_path = paths.workspace_dir / "phase3_artifacts" / "phase3_report.json"
    report = load_verified_phase3_report(p3_path)
    tasks_dir = tmp_path / "output_tasks"
    p2p_map = _passing_p2p_map_from_phase3(p3_path)

    checksums = compute_upstream_test_checksums(paths.repo_dir, DEFAULT_BASE_COMMIT)
    assert "tests/test_imports.py" in checksums
    assert len(checksums["tests/test_imports.py"]) == 64

    p4 = run_phase4_packaging(
        paths,
        phase3_report_path=p3_path,
        output_tasks_dir=tasks_dir,
        validation_report_path=tmp_path / "phase4_validation.json",
        build_docker=False,
        linux_passing_by_file=p2p_map,
    )
    assert p4.exact_five_task_dirs is True
    assert p4.all_passed is True
    assert p4.click_repo_clean is True
    assert len(p4.validations) == 5
    for val in p4.validations:
        assert val.harbor_lint_exit_code == 0
        assert val.harbor_lint_findings == []
        assert val.harbor_is_valid_dir is True
        assert val.toml_schema_valid is True
        assert val.patch_applies_to_fresh_base is True
        assert val.lf_line_endings_ok is True
        assert val.anti_leakage_ok is True
        assert val.cross_task_isolated is True

    # Negative check 1: Missing 5th directory breaks exact_five_task_dirs
    sample_task = report.tasks[0]
    first_dir = tasks_dir / sample_task.specification.slug
    (tasks_dir / "extra-stray-dir").mkdir()
    bad_dir_report = validate_phase4_output(
        tasks_dir,
        report,
        paths,
        p4.packages,
        expected_p2p_ids_by_file=p2p_map,
        build_docker=False,
    )
    assert bad_dir_report.exact_five_task_dirs is False
    assert bad_dir_report.all_passed is False
    (tasks_dir / "extra-stray-dir").rmdir()

    # Negative check 2: Bad base_commit in task.toml + CRLF in solve.sh + duplicate IDs
    toml_path = first_dir / "task.toml"
    orig_toml = toml_path.read_text(encoding="utf-8")
    toml_path.write_text(
        orig_toml.replace(DEFAULT_BASE_COMMIT, "0" * 40), encoding="utf-8", newline="\n"
    )
    solve_path = first_dir / "solution" / "solve.sh"
    solve_path.write_bytes(solve_path.read_bytes().replace(b"\n", b"\r\n"))

    f2p_path = first_dir / "tests" / "fail_to_pass.json"
    f2p_list: list[str] = json.loads(f2p_path.read_text(encoding="utf-8"))
    f2p_path.write_text(json.dumps([*f2p_list, f2p_list[0]]), encoding="utf-8", newline="\n")

    bad_val = validate_task_package(
        first_dir,
        sample_task,
        paths,
        expected_base_commit=DEFAULT_BASE_COMMIT,
        expected_repo_url=report.repo_url,
        all_task_slugs=[t.specification.slug for t in report.tasks],
        all_feature_filenames=[t.tests.test_filename for t in report.tasks],
        expected_p2p_ids_by_file=p2p_map,
        build_docker=False,
    )
    assert bad_val.passed is False
    assert bad_val.lf_line_endings_ok is False
    assert bad_val.manifests_valid_and_disjoint is False
    assert any("base_commit" in e for e in bad_val.errors)
    assert get_working_tree_status(paths.repo_dir) == []


def test_rendered_grade_script_enforces_integrity_and_rewards(tmp_path: Path) -> None:
    paths = FactoryPaths.from_root()
    p3_path = paths.workspace_dir / "phase3_artifacts" / "phase3_report.json"
    report = load_verified_phase3_report(p3_path)
    p2p_map = _passing_p2p_map_from_phase3(p3_path)
    tasks_dir = tmp_path / "tasks"

    pkg = build_task_package(
        report.tasks[0],
        paths,
        repo_url=report.repo_url,
        output_tasks_dir=tasks_dir,
        linux_passing_by_file=p2p_map,
    )

    fake_repo = tmp_path / "repo"
    (fake_repo / "tests").mkdir(parents=True)
    # Copy real blobs for tests listed in upstream_checksums
    checksums: dict[str, str] = json.loads(
        pkg.upstream_checksums_path.read_text(encoding="utf-8")
    )
    for rel_path in checksums:
        blob = subprocess.check_output(
            [
                "git",
                "-C",
                str(paths.repo_dir),
                "cat-file",
                "blob",
                f"{DEFAULT_BASE_COMMIT}:{rel_path}",
            ]
        )
        dest = fake_repo / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(blob)

    upstream_report = tmp_path / "upstream_check.json"
    subprocess.run(
        [
            sys.executable,
            str(pkg.grade_py_path),
            "--verify-upstream",
            "--checksums",
            str(pkg.upstream_checksums_path),
            "--repo-root",
            str(fake_repo),
            "--output",
            str(upstream_report),
        ],
        check=True,
    )
    assert json.loads(upstream_report.read_text())["ok"] is True

    f2p_ids: list[str] = json.loads(pkg.fail_to_pass_path.read_text(encoding="utf-8"))
    p2p_ids: list[str] = json.loads(pkg.pass_to_pass_path.read_text(encoding="utf-8"))

    ctrf_p2p = tmp_path / "ctrf_p2p.json"
    ctrf_f2p = tmp_path / "ctrf_f2p.json"
    breakdown = tmp_path / "breakdown.json"
    reward = tmp_path / "reward.txt"

    ctrf_p2p.write_text(
        json.dumps(
            {"results": {"tests": [{"name": n, "status": "passed"} for n in p2p_ids]}}
        )
    )
    ctrf_f2p.write_text(
        json.dumps(
            {"results": {"tests": [{"name": n, "status": "passed"} for n in f2p_ids]}}
        )
    )
    subprocess.run(
        [
            sys.executable,
            str(pkg.grade_py_path),
            "--upstream-report",
            str(upstream_report),
            "--ctrf-p2p",
            str(ctrf_p2p),
            "--ctrf-f2p",
            str(ctrf_f2p),
            "--p2p-manifest",
            str(pkg.pass_to_pass_path),
            "--f2p-manifest",
            str(pkg.fail_to_pass_path),
            "--breakdown",
            str(breakdown),
            "--reward-file",
            str(reward),
        ],
        check=True,
    )
    assert reward.read_text().strip() == "1"

    # Baseline (f2p failing) -> reward 0
    ctrf_f2p.write_text(
        json.dumps(
            {"results": {"tests": [{"name": n, "status": "failed"} for n in f2p_ids]}}
        )
    )
    subprocess.run(
        [
            sys.executable,
            str(pkg.grade_py_path),
            "--upstream-report",
            str(upstream_report),
            "--ctrf-p2p",
            str(ctrf_p2p),
            "--ctrf-f2p",
            str(ctrf_f2p),
            "--p2p-manifest",
            str(pkg.pass_to_pass_path),
            "--f2p-manifest",
            str(pkg.fail_to_pass_path),
            "--breakdown",
            str(breakdown),
            "--reward-file",
            str(reward),
        ],
        check=True,
    )
    assert reward.read_text().strip() == "0"

    # Upstream tampering -> reward 0 even if all tests pass
    (fake_repo / "tests" / "test_imports.py").write_text("def test_hack(): pass\n")
    subprocess.run(
        [
            sys.executable,
            str(pkg.grade_py_path),
            "--verify-upstream",
            "--checksums",
            str(pkg.upstream_checksums_path),
            "--repo-root",
            str(fake_repo),
            "--output",
            str(upstream_report),
        ],
        check=True,
    )
    assert json.loads(upstream_report.read_text())["ok"] is False
    ctrf_f2p.write_text(
        json.dumps(
            {"results": {"tests": [{"name": n, "status": "passed"} for n in f2p_ids]}}
        )
    )
    subprocess.run(
        [
            sys.executable,
            str(pkg.grade_py_path),
            "--upstream-report",
            str(upstream_report),
            "--ctrf-p2p",
            str(ctrf_p2p),
            "--ctrf-f2p",
            str(ctrf_f2p),
            "--p2p-manifest",
            str(pkg.pass_to_pass_path),
            "--f2p-manifest",
            str(pkg.fail_to_pass_path),
            "--breakdown",
            str(breakdown),
            "--reward-file",
            str(reward),
        ],
        check=True,
    )
    assert reward.read_text().strip() == "0"
