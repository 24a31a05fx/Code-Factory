"""Automated Harbor 0.25.0 schema, lint, anti-leakage, patch, and Docker build validation."""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from harbor.models.task.config import TaskConfig
from harbor.models.task.task import Task

from code_factory.config import FactoryPaths
from code_factory.git_ops import verify_repository_integrity
from code_factory.packaging.harbor_builder import to_harbor_f2p_node_id
from code_factory.packaging.models import (
    DockerImageBuildResult,
    HarborPackagePaths,
    Phase4ReportData,
    TaskPackageValidationResult,
)
from code_factory.synthesis.models import Phase3ReportData, SynthesizedTaskResult


def _find_harbor_cli() -> str:
    candidate = Path(sys.executable).parent / (
        "harbor.exe" if os.name == "nt" else "harbor"
    )
    if candidate.is_file():
        return str(candidate)
    which_harbor = shutil.which("harbor")
    if which_harbor:
        return which_harbor
    raise FileNotFoundError("Could not locate `harbor` CLI executable.")


def run_harbor_lint(task_dir: Path) -> tuple[int, list[str]]:
    """Execute `harbor lint <task_dir> --json` and return (exit_code, formatted_findings)."""
    cli = _find_harbor_cli()
    res = subprocess.run(
        [cli, "lint", str(task_dir), "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    findings: list[str] = []
    raw_out = res.stdout.strip()
    if raw_out:
        try:
            decoded: Any = json.loads(raw_out)
            if isinstance(decoded, list):
                findings = [
                    f"{item.get('rule', '?')}: {item.get('message', '')}"
                    if isinstance(item, dict)
                    else str(item)
                    for item in decoded
                ]
            else:
                findings = [str(decoded)]
        except json.JSONDecodeError:
            findings = [raw_out]
    if res.returncode != 0 and not findings and res.stderr.strip():
        findings = [res.stderr.strip()]
    return res.returncode, findings


def _extract_test_func_names_from_source(source: str, filename: str) -> set[str]:
    tree = ast.parse(source, filename=filename)
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
            "test_"
        ):
            names.add(node.name)
    return names


def _verify_manifest_against_tree(
    manifest_ids: list[str],
    *,
    root_dir: Path | None,
    git_repo_and_commit: tuple[Path, str] | None = None,
) -> tuple[bool, list[str]]:
    """Confirm non-empty, unique IDs referencing real files and defined test_* functions."""
    errors: list[str] = []
    if not manifest_ids:
        errors.append("Manifest list is empty.")
        return False, errors

    if len(manifest_ids) != len(set(manifest_ids)):
        errors.append("Manifest contains duplicate test node IDs.")

    cached_funcs: dict[str, set[str]] = {}
    for node_id in manifest_ids:
        if "::" not in node_id:
            errors.append(f"Invalid pytest node ID without '::': {node_id!r}")
            continue
        file_part, test_part = node_id.split("::", 1)
        func_name = test_part.split("[", 1)[0]
        if file_part not in cached_funcs:
            if root_dir is not None:
                target = root_dir / file_part
                if not target.is_file():
                    errors.append(f"Manifest references missing test file {file_part!r}.")
                    cached_funcs[file_part] = set()
                    continue
                src = target.read_text(encoding="utf-8")
            elif git_repo_and_commit is not None:
                repo_dir, base_commit = git_repo_and_commit
                blob_res = subprocess.run(
                    ["git", "-C", str(repo_dir), "cat-file", "blob", f"{base_commit}:{file_part}"],
                    capture_output=True,
                    check=False,
                )
                if blob_res.returncode != 0:
                    errors.append(
                        f"Manifest references missing Click file {file_part!r} at {base_commit}."
                    )
                    cached_funcs[file_part] = set()
                    continue
                src = blob_res.stdout.decode("utf-8")
            else:
                errors.append(f"No lookup root configured for {file_part!r}.")
                cached_funcs[file_part] = set()
                continue
            cached_funcs[file_part] = _extract_test_func_names_from_source(src, file_part)

        if func_name not in cached_funcs[file_part]:
            errors.append(
                f"Manifest node {node_id!r} references missing function {func_name!r} "
                f"in {file_part!r}."
            )

    return not errors, errors


def verify_patch_applies_to_fresh_base(
    repo_dir: Path,
    base_commit: str,
    patch_path: Path,
    modified_files: list[str],
) -> tuple[bool, str]:
    """Extract unmodified files from base_commit and test `git apply --check`."""
    patch_text = patch_path.read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        for rel_path in modified_files:
            blob_res = subprocess.run(
                ["git", "-C", str(repo_dir), "cat-file", "blob", f"{base_commit}:{rel_path}"],
                capture_output=True,
                check=False,
            )
            if blob_res.returncode != 0:
                return False, f"Failed extracting {base_commit}:{rel_path}"
            dest = tmp_path / rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(blob_res.stdout)

        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True, capture_output=True)
        subprocess.run(
            ["git", "config", "core.autocrlf", "false"],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "config", "user.email", "validator@example.invalid"],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "Validator"],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )
        subprocess.run(["git", "add", "."], cwd=tmp_path, check=True, capture_output=True)
        subprocess.run(
            ["git", "commit", "-q", "-m", "base"],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )
        tmp_patch = tmp_path / "solution.patch"
        tmp_patch.write_text(patch_text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
        check_res = subprocess.run(
            ["git", "apply", "--check", str(tmp_patch)],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
        if check_res.returncode != 0:
            return False, (check_res.stderr or check_res.stdout).strip()
        return True, ""


def _build_docker_context(context_dir: Path, image_tag: str, role: str) -> DockerImageBuildResult:
    res = subprocess.run(
        ["docker", "build", "-t", image_tag, str(context_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    combined = (res.stdout or "") + "\n" + (res.stderr or "")
    tail = "\n".join(combined.strip().splitlines()[-20:])
    return DockerImageBuildResult(
        role=role,
        image_tag=image_tag,
        context_dir=str(context_dir),
        exit_code=res.returncode,
        succeeded=(res.returncode == 0),
        output_tail=tail,
    )


def validate_task_package(
    task_dir: Path,
    phase3_task: SynthesizedTaskResult,
    paths: FactoryPaths,
    *,
    expected_base_commit: str,
    expected_repo_url: str,
    all_task_slugs: list[str],
    all_feature_filenames: list[str],
    expected_p2p_ids_by_file: dict[str, list[str]] | None = None,
    build_docker: bool = True,
) -> TaskPackageValidationResult:
    """Run all Harbor schema, layout, manifest, anti-leak, patch, and Docker checks on one task."""
    spec = phase3_task.specification
    tests_bundle = phase3_task.tests
    errors: list[str] = []

    required_paths = [
        task_dir / "instruction.md",
        task_dir / "task.toml",
        task_dir / "environment" / "Dockerfile",
        task_dir / "solution" / "solve.sh",
        task_dir / "solution" / "solution.patch",
        task_dir / "tests" / "Dockerfile",
        task_dir / "tests" / "test.sh",
        task_dir / "tests" / "grade.py",
        task_dir / "tests" / "fail_to_pass.json",
        task_dir / "tests" / "pass_to_pass.json",
        task_dir / "tests" / "upstream_checksums.json",
        task_dir / "tests" / "feature_tests" / tests_bundle.test_filename,
    ]
    missing_files = [
        p.relative_to(task_dir).as_posix() for p in required_paths if not p.is_file()
    ]
    required_files_present = not missing_files
    if missing_files:
        errors.append(f"Missing required files: {missing_files}")

    lf_bad = [
        p.relative_to(task_dir).as_posix()
        for p in required_paths
        if p.is_file() and b"\r\n" in p.read_bytes()
    ]
    lf_ok = not lf_bad
    if lf_bad:
        errors.append(f"CRLF line endings found in: {lf_bad}")

    toml_schema_valid = False
    base_sha_ok = False
    toml_path = task_dir / "task.toml"
    if toml_path.is_file():
        try:
            cfg = TaskConfig.model_validate_toml(toml_path.read_text(encoding="utf-8"))
            toml_schema_valid = True
            if cfg.metadata.get("base_commit") != expected_base_commit:
                errors.append(
                    f"[metadata].base_commit mismatch: got {cfg.metadata.get('base_commit')!r}"
                )
            elif cfg.metadata.get("repository") != expected_repo_url:
                errors.append(
                    f"[metadata].repository mismatch: got {cfg.metadata.get('repository')!r}"
                )
            else:
                base_sha_ok = True
        except Exception as exc:
            errors.append(f"TaskConfig validation failed: {exc}")

    harbor_valid_dir = False
    try:
        harbor_valid_dir = bool(Task.is_valid_dir(task_dir))
        if not harbor_valid_dir:
            errors.append("Harbor Task.is_valid_dir(task_dir) returned False.")
    except Exception as exc:
        errors.append(f"Task.is_valid_dir raised {exc}")

    lint_exit, lint_findings = run_harbor_lint(task_dir)
    if lint_exit != 0 or lint_findings:
        errors.append(f"harbor lint failed (exit={lint_exit}): {lint_findings}")

    f2p_ids: list[str] = []
    p2p_ids: list[str] = []
    manifests_valid = False
    manifests_complete = False
    try:
        raw_f2p: Any = json.loads((task_dir / "tests" / "fail_to_pass.json").read_text())
        raw_p2p: Any = json.loads((task_dir / "tests" / "pass_to_pass.json").read_text())
        if not isinstance(raw_f2p, list) or not all(isinstance(x, str) for x in raw_f2p):
            errors.append("fail_to_pass.json must be a JSON list of strings.")
        else:
            f2p_ids = raw_f2p
        if not isinstance(raw_p2p, list) or not all(isinstance(x, str) for x in raw_p2p):
            errors.append("pass_to_pass.json must be a JSON list of strings.")
        else:
            p2p_ids = raw_p2p

        f2p_ok, f2p_errs = _verify_manifest_against_tree(
            f2p_ids, root_dir=task_dir / "tests"
        )
        p2p_ok, p2p_errs = _verify_manifest_against_tree(
            p2p_ids,
            root_dir=None,
            git_repo_and_commit=(paths.repo_dir, expected_base_commit),
        )
        overlap = sorted(set(f2p_ids) & set(p2p_ids))
        if overlap:
            errors.append(f"Duplicate entries across fail_to_pass & pass_to_pass: {overlap}")
        errors.extend(f2p_errs)
        errors.extend(p2p_errs)
        manifests_valid = f2p_ok and p2p_ok and not overlap

        expected_f2p = [
            to_harbor_f2p_node_id(nid, tests_bundle.test_filename)
            for nid in tests_bundle.fail_to_pass_ids
        ]
        if sorted(f2p_ids) != sorted(expected_f2p):
            errors.append("fail_to_pass.json omits or alters Phase 3 F2P test IDs.")
            manifests_complete = False
        elif expected_p2p_ids_by_file is not None:
            expected_p2p: set[str] = set()
            for rel_file in tests_bundle.relevant_pass_to_pass_files:
                expected_p2p.update(expected_p2p_ids_by_file.get(rel_file, ()))
            missing_p2p = sorted(expected_p2p - set(p2p_ids))
            if missing_p2p:
                errors.append(
                    f"pass_to_pass.json omitted {len(missing_p2p)} runnable tests: "
                    f"{missing_p2p[:5]}"
                )
                manifests_complete = False
            else:
                manifests_complete = True
        else:
            manifests_complete = bool(p2p_ids)
    except Exception as exc:
        errors.append(f"Failed manifest validation: {exc}")

    patch_ok, patch_err = verify_patch_applies_to_fresh_base(
        paths.repo_dir,
        expected_base_commit,
        task_dir / "solution" / "solution.patch",
        phase3_task.patch.modified_files,
    )
    if not patch_ok:
        errors.append(f"Patch failed fresh-base git apply --check: {patch_err}")

    spec_match_ok = False
    try:
        instr_text = (task_dir / "instruction.md").read_text(encoding="utf-8").replace("\r\n", "\n")
        feat_text = (
            (task_dir / "tests" / "feature_tests" / tests_bundle.test_filename)
            .read_text(encoding="utf-8")
            .replace("\r\n", "\n")
        )
        sol_text = (
            (task_dir / "solution" / "solution.patch")
            .read_text(encoding="utf-8")
            .replace("\r\n", "\n")
        )
        exp_instr = spec.instruction_markdown
        if not exp_instr.endswith("\n"):
            exp_instr += "\n"
        exp_feat = tests_bundle.test_source
        if not exp_feat.endswith("\n"):
            exp_feat += "\n"
        exp_sol = phase3_task.patch.patch_text
        if not exp_sol.endswith("\n"):
            exp_sol += "\n"
        spec_match_ok = (
            instr_text == exp_instr and feat_text == exp_feat and sol_text == exp_sol
        )
        if not spec_match_ok:
            errors.append(
                "Generated instruction.md, tests, or patch diverged from Phase 3 artifacts."
            )
    except Exception as exc:
        errors.append(f"Phase 3 content comparison error: {exc}")

    anti_leak_ok = True
    env_df = (task_dir / "environment" / "Dockerfile").read_text(encoding="utf-8")
    ver_df = (task_dir / "tests" / "Dockerfile").read_text(encoding="utf-8")
    if (
        expected_base_commit not in env_df
        or expected_base_commit not in ver_df
        or "rm -rf /workspace/.git" not in env_df
        or "COPY" in env_df
        or "tests/" in env_df
        or "solution/" in env_df
    ):
        anti_leak_ok = False
        errors.append("Agent Dockerfile failed anti-leakage / base_commit pinning audit.")
    if "COPY . /tests/" not in ver_df:
        anti_leak_ok = False
        errors.append("Verifier Dockerfile must COPY . /tests/ for separate mode.")

    # Verify instruction & black-box feature tests never leak internal patch diffs
    instr_lower = (task_dir / "instruction.md").read_text(encoding="utf-8").lower()
    if "solution.patch" in instr_lower or "diff --git" in instr_lower:
        anti_leak_ok = False
        errors.append("instruction.md references patch internals.")

    # Cross-task isolation: no files or identifiers belonging to other shortlist tasks
    cross_ok = True
    feature_files = [
        p.name for p in (task_dir / "tests" / "feature_tests").iterdir() if p.is_file()
    ]
    if feature_files != [tests_bundle.test_filename]:
        cross_ok = False
        errors.append(f"Unexpected feature_tests contents: {feature_files}")
    other_slugs = [s for s in all_task_slugs if s != spec.slug]
    other_test_files = [f for f in all_feature_filenames if f != tests_bundle.test_filename]
    files_to_scan = [
        task_dir / "instruction.md",
        task_dir / "task.toml",
        task_dir / "tests" / "test.sh",
        task_dir / "tests" / "feature_tests" / tests_bundle.test_filename,
    ]
    for scan_path in files_to_scan:
        content = scan_path.read_text(encoding="utf-8")
        for other_slug in other_slugs:
            if other_slug in content:
                cross_ok = False
                errors.append(f"{scan_path.name} references other task slug {other_slug!r}.")
        for other_tf in other_test_files:
            if other_tf in content:
                cross_ok = False
                errors.append(f"{scan_path.name} references other feature test {other_tf!r}.")

    docker_builds: list[DockerImageBuildResult] = []
    if build_docker:
        agent_img = _build_docker_context(
            task_dir / "environment",
            f"code-factory-phase4-agent-{spec.slug}:latest",
            "agent",
        )
        ver_img = _build_docker_context(
            task_dir / "tests",
            f"code-factory-phase4-verifier-{spec.slug}:latest",
            "verifier",
        )
        docker_builds.extend([agent_img, ver_img])
        if not agent_img.succeeded:
            errors.append(f"Agent Docker build failed:\n{agent_img.output_tail}")
        if not ver_img.succeeded:
            errors.append(f"Verifier Docker build failed:\n{ver_img.output_tail}")

    passed = (
        required_files_present
        and lf_ok
        and toml_schema_valid
        and base_sha_ok
        and harbor_valid_dir
        and lint_exit == 0
        and not lint_findings
        and manifests_valid
        and manifests_complete
        and patch_ok
        and spec_match_ok
        and anti_leak_ok
        and cross_ok
        and all(b.succeeded for b in docker_builds)
        and not errors
    )

    return TaskPackageValidationResult(
        slug=spec.slug,
        task_dir=str(task_dir),
        base_commit=expected_base_commit,
        required_files_present=required_files_present,
        lf_line_endings_ok=lf_ok,
        toml_schema_valid=toml_schema_valid,
        harbor_is_valid_dir=harbor_valid_dir,
        harbor_lint_exit_code=lint_exit,
        harbor_lint_findings=lint_findings,
        fail_to_pass_count=len(f2p_ids),
        pass_to_pass_count=len(p2p_ids),
        manifests_valid_and_disjoint=manifests_valid,
        manifests_complete=manifests_complete,
        patch_applies_to_fresh_base=patch_ok,
        spec_and_tests_match_phase3=spec_match_ok,
        anti_leakage_ok=anti_leak_ok,
        cross_task_isolated=cross_ok,
        docker_builds=docker_builds,
        errors=errors,
        passed=passed,
    )


def validate_phase4_output(
    output_tasks_dir: Path,
    phase3_report: Phase3ReportData,
    paths: FactoryPaths,
    built_packages: list[HarborPackagePaths],
    *,
    expected_p2p_ids_by_file: dict[str, list[str]] | None = None,
    build_docker: bool = True,
) -> Phase4ReportData:
    """Validate all 5 Harbor packages under output_tasks_dir against every Phase 4 gate."""
    from code_factory.config import TargetRepoPolicy

    dirs = (
        sorted(p.name for p in output_tasks_dir.iterdir() if p.is_dir())
        if output_tasks_dir.is_dir()
        else []
    )
    expected_slugs = [t.specification.slug for t in phase3_report.tasks]
    exact_five = len(dirs) == 5 and sorted(dirs) == sorted(expected_slugs)

    all_filenames = [t.tests.test_filename for t in phase3_report.tasks]
    validations: list[TaskPackageValidationResult] = []
    for task_result in phase3_report.tasks:
        tdir = output_tasks_dir / task_result.specification.slug
        validations.append(
            validate_task_package(
                tdir,
                task_result,
                paths,
                expected_base_commit=phase3_report.base_commit,
                expected_repo_url=phase3_report.repo_url,
                all_task_slugs=expected_slugs,
                all_feature_filenames=all_filenames,
                expected_p2p_ids_by_file=expected_p2p_ids_by_file,
                build_docker=build_docker,
            )
        )

    integrity = verify_repository_integrity(
        paths.repo_dir,
        TargetRepoPolicy(
            repo_url=phase3_report.repo_url,
            base_commit=phase3_report.base_commit,
        ),
    )

    all_passed = (
        exact_five
        and integrity.is_clean
        and integrity.head_commit == phase3_report.base_commit
        and len(validations) == 5
        and all(v.passed for v in validations)
    )

    return Phase4ReportData(
        base_commit=phase3_report.base_commit,
        repo_url=phase3_report.repo_url,
        output_tasks_dir=str(output_tasks_dir),
        exact_five_task_dirs=exact_five,
        task_slugs=dirs,
        packages=built_packages,
        validations=validations,
        click_repo_clean=integrity.is_clean,
        click_head_commit=integrity.head_commit,
        all_passed=all_passed,
    )
