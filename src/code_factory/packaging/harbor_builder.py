"""Deterministic Harbor 0.25.0 task package builder using LF Jinja2 templates."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

from jinja2 import Environment, PackageLoader

from code_factory.config import FactoryPaths
from code_factory.packaging.models import HarborPackagePaths
from code_factory.synthesis.models import SynthesizedTaskResult


class PackagingError(RuntimeError):
    """Raised when Phase 3 artifacts fail preconditions or cannot be packaged cleanly."""


def _template_env() -> Environment:
    return Environment(
        loader=PackageLoader("code_factory.synthesis", "templates"),
        autoescape=False,
        keep_trailing_newline=True,
    )


def _normalize_lf(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if normalized and not normalized.endswith("\n"):
        normalized += "\n"
    return normalized


def _write_lf(path: Path, content: str, *, executable: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_normalize_lf(content), encoding="utf-8", newline="\n")
    if executable and os.name != "nt":
        path.chmod(0o755)


def compute_upstream_test_checksums(repo_dir: Path, base_commit: str) -> dict[str, str]:
    """Compute SHA-256 digests of every Git blob under tests/ at pinned base_commit."""
    ls_res = subprocess.run(
        ["git", "-C", str(repo_dir), "ls-tree", "-r", "--name-only", base_commit, "--", "tests"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if ls_res.returncode != 0:
        raise PackagingError(
            f"Failed to enumerate upstream tests at {base_commit}: {ls_res.stderr.strip()}"
        )

    checksums: dict[str, str] = {}
    for rel_path in sorted(line.strip() for line in ls_res.stdout.splitlines() if line.strip()):
        blob_res = subprocess.run(
            ["git", "-C", str(repo_dir), "cat-file", "blob", f"{base_commit}:{rel_path}"],
            capture_output=True,
            check=False,
        )
        if blob_res.returncode != 0:
            err = blob_res.stderr.decode("utf-8", errors="replace").strip()
            raise PackagingError(
                f"Failed to read Git blob {base_commit}:{rel_path}: {err}"
            )
        checksums[rel_path] = hashlib.sha256(blob_res.stdout).hexdigest()
    return checksums


def to_harbor_f2p_node_id(node_id: str, test_filename: str) -> str:
    """Convert Phase 3 `tests/<file>::...` node ID into Harbor `feature_tests/<file>::...`."""
    phase3_prefix = f"tests/{test_filename}::"
    harbor_prefix = f"feature_tests/{test_filename}::"
    if node_id.startswith(harbor_prefix):
        return node_id
    if node_id.startswith(phase3_prefix):
        return harbor_prefix + node_id.removeprefix(phase3_prefix)
    raise PackagingError(
        f"Unexpected fail_to_pass node ID {node_id!r} for feature file {test_filename!r}."
    )


def _resolve_repo_git_url(repo_url: str) -> str:
    cleaned = repo_url.strip().rstrip("/")
    return cleaned if cleaned.endswith(".git") else f"{cleaned}.git"


def build_task_package(
    task_result: SynthesizedTaskResult,
    paths: FactoryPaths,
    *,
    repo_url: str,
    output_tasks_dir: Path | None = None,
    upstream_checksums: dict[str, str] | None = None,
    linux_passing_by_file: dict[str, list[str]] | None = None,
    require_stage_c_pass: bool = True,
) -> HarborPackagePaths:
    """Assemble one deterministic Harbor 0.25.0 task directory from verified Phase 3 output."""
    spec = task_result.specification
    patch = task_result.patch
    tests_bundle = task_result.tests
    stage_c = task_result.stage_c

    if require_stage_c_pass and not stage_c.passed:
        raise PackagingError(
            f"Refusing to package {spec.slug!r}: Stage C dual-execution did not pass."
        )
    if not patch.apply_check_passed:
        raise PackagingError(
            f"Refusing to package {spec.slug!r}: solution.patch failed apply check."
        )

    tasks_root = output_tasks_dir or (paths.root_dir / "output" / "tasks")
    task_dir = tasks_root / spec.slug
    env_dir = task_dir / "environment"
    sol_dir = task_dir / "solution"
    tests_dir = task_dir / "tests"
    feature_dir = tests_dir / "feature_tests"

    checksums = (
        upstream_checksums
        if upstream_checksums is not None
        else compute_upstream_test_checksums(paths.repo_dir, spec.base_commit)
    )

    f2p_ids = [
        to_harbor_f2p_node_id(nid, tests_bundle.test_filename)
        for nid in tests_bundle.fail_to_pass_ids
    ]

    if linux_passing_by_file is not None:
        p2p_ids: list[str] = []
        seen_p2p: set[str] = set()
        for rel_file in tests_bundle.relevant_pass_to_pass_files:
            for nid in linux_passing_by_file.get(rel_file, ()):
                if nid not in seen_p2p:
                    seen_p2p.add(nid)
                    p2p_ids.append(nid)
    else:
        p2p_ids = list(dict.fromkeys(tests_bundle.pass_to_pass_ids))

    p2p_files_seen = sorted(
        {
            *(f"/workspace/{f}" for f in tests_bundle.relevant_pass_to_pass_files),
            *(f"/workspace/{nid.split('::', 1)[0]}" for nid in p2p_ids),
        }
    )

    jinja = _template_env()
    description_summary = f"{spec.title}: {spec.objective}".replace("\n", " ").strip()
    git_url = _resolve_repo_git_url(repo_url)

    task_toml_text = jinja.get_template("task.toml.j2").render(
        slug=spec.slug,
        description_toml=json.dumps(description_summary),
        subsystem_toml=json.dumps(spec.subsystem),
        base_commit=spec.base_commit,
        repo_url=repo_url,
        difficulty=spec.difficulty,
        archetype_toml=json.dumps(spec.archetype),
    )
    agent_dockerfile = jinja.get_template("Dockerfile.agent.j2").render(
        repo_git_url=git_url,
        base_commit=spec.base_commit,
    )
    verifier_dockerfile = jinja.get_template("Dockerfile.verifier.j2").render(
        repo_git_url=git_url,
        base_commit=spec.base_commit,
    )
    solve_sh = jinja.get_template("solve.sh.j2").render()
    test_sh = jinja.get_template("test.sh.j2").render(
        p2p_file_args=" ".join(p2p_files_seen),
        feature_test_filename=tests_bundle.test_filename,
    )
    grade_py = jinja.get_template("grade.py.j2").render()

    instruction_path = task_dir / "instruction.md"
    task_toml_path = task_dir / "task.toml"
    agent_dockerfile_path = env_dir / "Dockerfile"
    solve_sh_path = sol_dir / "solve.sh"
    solution_patch_path = sol_dir / "solution.patch"
    verifier_dockerfile_path = tests_dir / "Dockerfile"
    test_sh_path = tests_dir / "test.sh"
    grade_py_path = tests_dir / "grade.py"
    fail_to_pass_path = tests_dir / "fail_to_pass.json"
    pass_to_pass_path = tests_dir / "pass_to_pass.json"
    upstream_checksums_path = tests_dir / "upstream_checksums.json"
    feature_test_path = feature_dir / tests_bundle.test_filename

    _write_lf(instruction_path, spec.instruction_markdown)
    _write_lf(task_toml_path, task_toml_text)
    _write_lf(agent_dockerfile_path, agent_dockerfile)
    _write_lf(solve_sh_path, solve_sh, executable=True)
    _write_lf(solution_patch_path, patch.patch_text)
    _write_lf(verifier_dockerfile_path, verifier_dockerfile)
    _write_lf(test_sh_path, test_sh, executable=True)
    _write_lf(grade_py_path, grade_py)
    _write_lf(fail_to_pass_path, json.dumps(f2p_ids, indent=2))
    _write_lf(pass_to_pass_path, json.dumps(p2p_ids, indent=2))
    _write_lf(upstream_checksums_path, json.dumps(checksums, indent=2, sort_keys=True))
    _write_lf(feature_test_path, tests_bundle.test_source)

    return HarborPackagePaths(
        slug=spec.slug,
        task_dir=task_dir,
        instruction_path=instruction_path,
        task_toml_path=task_toml_path,
        agent_dockerfile_path=agent_dockerfile_path,
        solve_sh_path=solve_sh_path,
        solution_patch_path=solution_patch_path,
        verifier_dockerfile_path=verifier_dockerfile_path,
        test_sh_path=test_sh_path,
        grade_py_path=grade_py_path,
        fail_to_pass_path=fail_to_pass_path,
        pass_to_pass_path=pass_to_pass_path,
        upstream_checksums_path=upstream_checksums_path,
        feature_test_path=feature_test_path,
    )
