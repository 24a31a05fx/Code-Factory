"""Deterministic pytest suite structure and node ID discovery."""

from __future__ import annotations

import ast
import re
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Literal

from code_factory.analyzer.models import TestFileSummary, TestInventory
from code_factory.analyzer.repo_analyzer import classify_module_subsystem
from code_factory.config import FactoryPaths
from code_factory.git_ops import assert_clean_worktree

_COLLECT_NODE_RE = re.compile(r"^tests/.+::.+$")
_COLLECT_SLASH_RE = re.compile(
    r"(\d+)/(\d+)\s+tests?\s+collected(?:\s+\((\d+)\s+deselected\))?"
)
_COLLECT_LEGACY_RE = re.compile(
    r"(\d+)\s+tests?\s+collected(?:,\s+(\d+)\s+deselected)?(?:,\s+(\d+)\s+selected)?"
)

_FILENAME_SUBSYSTEM_HINTS: dict[str, str] = {
    "test_abort_interrupt.py": "core_runtime",
    "test_arguments.py": "core_runtime",
    "test_basic.py": "core_runtime",
    "test_chain.py": "core_runtime",
    "test_commands.py": "core_runtime",
    "test_command_decorators.py": "decorators",
    "test_compat.py": "utilities_compat",
    "test_context.py": "core_runtime",
    "test_custom_classes.py": "core_runtime",
    "test_defaults.py": "core_runtime",
    "test_deprecations.py": "public_api_root",
    "test_formatting.py": "formatting",
    "test_imports.py": "public_api_root",
    "test_info_dict.py": "core_runtime",
    "test_normalization.py": "parser",
    "test_options.py": "core_runtime",
    "test_parser.py": "parser",
    "test_shell_completion.py": "shell_completion",
    "test_stream_lifecycle.py": "testing_harness",
    "test_termui.py": "terminal_ui",
    "test_testing.py": "testing_harness",
}


def _classify_test_file(
    rel_path: str,
) -> Literal["pytest_unit", "pytest_submodule", "conftest", "typing_check"]:
    parts = Path(rel_path).parts
    if len(parts) >= 2 and parts[1] == "typing":
        return "typing_check"
    if parts[-1] == "conftest.py":
        return "conftest"
    if len(parts) > 2:
        return "pytest_submodule"
    return "pytest_unit"


def _inspect_test_file(file_path: Path, repo_root: Path) -> TestFileSummary:
    source = file_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(file_path))
    rel_path = file_path.relative_to(repo_root).as_posix()
    category = _classify_test_file(rel_path)

    imported_mods: set[str] = set()
    test_funcs: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "click" or alias.name.startswith("click."):
                    imported_mods.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module == "click" or node.module.startswith("click."):
                if node.module == "click":
                    for alias in node.names:
                        candidate = f"click.{alias.name}"
                        if (repo_root / "src" / "click" / f"{alias.name}.py").is_file():
                            imported_mods.add(candidate)
                    imported_mods.add("click")
                else:
                    imported_mods.add(node.module)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("test_"):
                test_funcs.append(node.name)

    subsystems: set[str] = set()
    parts = Path(rel_path).parts
    if len(parts) >= 3:
        parent_dir = parts[1]
        if parent_dir == "test_types":
            subsystems.add("parameter_types")
        elif parent_dir == "test_exceptions":
            subsystems.add("exceptions")
        elif parent_dir == "test_utils":
            if "termui" in parts[-1] or parts[-1] in {
                "test_confirm.py",
                "test_prompt.py",
                "test_style.py",
                "test_echo_via_pager.py",
            }:
                subsystems.add("terminal_ui")
            else:
                subsystems.add("utilities_compat")
    filename = parts[-1]
    if filename in _FILENAME_SUBSYSTEM_HINTS:
        subsystems.add(_FILENAME_SUBSYSTEM_HINTS[filename])

    for mod in imported_mods:
        if mod != "click":
            sub = classify_module_subsystem(mod)
            if sub != "internal":
                subsystems.add(sub)

    if not subsystems and category != "conftest":
        subsystems.add("core_runtime")

    has_stress_marker = "pytest.mark.stress" in source or "@pytest.mark.stress" in source

    return TestFileSummary(
        relative_path=rel_path,
        category=category,
        target_subsystems=sorted(subsystems),
        imported_click_modules=sorted(imported_mods),
        static_test_functions=sorted(dict.fromkeys(test_funcs)),
        has_stress_marker=has_stress_marker,
    )


def _node_to_rel_file(node_id: str) -> str:
    return node_id.split("::", 1)[0]


def _run_pytest_collect_only(
    repo_dir: Path, python_exe: Path, pytest_cache_dir: Path
) -> tuple[str, str]:
    pytest_cache_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(python_exe),
        "-m",
        "pytest",
        "--collect-only",
        "-q",
        "-o",
        f"cache_dir={pytest_cache_dir}",
    ]
    proc = subprocess.run(
        cmd,
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"pytest --collect-only failed with code {proc.returncode}:\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    display_cmd = (
        f"{python_exe.name} -m pytest --collect-only -q -o cache_dir={pytest_cache_dir}"
    )
    return proc.stdout, display_cmd


def analyze_test_suite(
    paths: FactoryPaths,
    *,
    collect_nodes: bool = True,
) -> TestInventory:
    """Analyze Click's test directory layout and optionally run pytest --collect-only."""
    repo_dir = paths.repo_dir.resolve()
    tests_dir = repo_dir / "tests"
    if not tests_dir.is_dir():
        raise FileNotFoundError(f"Expected tests/ directory at {tests_dir}")

    assert_clean_worktree(repo_dir)

    test_files: list[TestFileSummary] = []
    for py_file in sorted(tests_dir.rglob("*.py")):
        if "__pycache__" in py_file.parts:
            continue
        test_files.append(_inspect_test_file(py_file, repo_dir))

    pytest_file_count = sum(
        1 for tf in test_files if tf.category in {"pytest_unit", "pytest_submodule"}
    )
    typing_file_count = sum(1 for tf in test_files if tf.category == "typing_check")

    selected_nodes: list[str] = []
    collected_total = 0
    selected_count = 0
    deselected_count = 0
    collection_command = "static_ast_only"

    if collect_nodes:
        if not paths.click_python.is_file():
            raise FileNotFoundError(
                f"Click test interpreter not found at {paths.click_python}"
            )
        stdout, collection_command = _run_pytest_collect_only(
            repo_dir, paths.click_python, paths.pytest_cache_dir
        )
        for line in stdout.splitlines():
            stripped = line.strip()
            if _COLLECT_NODE_RE.match(stripped):
                selected_nodes.append(stripped)
            else:
                m_slash = _COLLECT_SLASH_RE.search(stripped)
                if m_slash:
                    selected_count = int(m_slash.group(1))
                    collected_total = int(m_slash.group(2))
                    deselected_count = int(m_slash.group(3) or 0)
                    continue
                m_leg = _COLLECT_LEGACY_RE.search(stripped)
                if m_leg:
                    collected_total = int(m_leg.group(1))
                    deselected_count = int(m_leg.group(2) or 0)
                    selected_count = int(m_leg.group(3) or len(selected_nodes))

        if selected_count == 0:
            selected_count = len(selected_nodes)
        if collected_total == 0:
            collected_total = selected_count + deselected_count

        assert_clean_worktree(repo_dir)

    file_to_subs = {tf.relative_path: tf.target_subsystems for tf in test_files}
    coverage_counts: dict[str, int] = defaultdict(int)
    for node_id in selected_nodes:
        rel_file = _node_to_rel_file(node_id)
        for sub in file_to_subs.get(rel_file, []):
            coverage_counts[sub] += 1

    files_by_subsystem: dict[str, list[str]] = defaultdict(list)
    for tf in test_files:
        if tf.category in {"pytest_unit", "pytest_submodule"}:
            for sub in tf.target_subsystems:
                files_by_subsystem[sub].append(tf.relative_path)

    return TestInventory(
        total_files=len(test_files),
        pytest_files=pytest_file_count,
        typing_files=typing_file_count,
        test_files=test_files,
        collected_total=collected_total,
        selected_default_count=selected_count,
        deselected_default_count=deselected_count,
        selected_node_ids=selected_nodes,
        collection_command=collection_command,
        coverage_by_subsystem=dict(sorted(coverage_counts.items())),
        test_files_by_subsystem={
            k: sorted(v) for k, v in sorted(files_by_subsystem.items())
        },
    )
