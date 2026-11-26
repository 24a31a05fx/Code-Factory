"""Unit tests for Click AST repository analyzer and invariant extraction."""

from __future__ import annotations

import subprocess
from pathlib import Path

from code_factory.analyzer.models import TestInventory
from code_factory.analyzer.repo_analyzer import (
    analyze_repository,
    classify_module_subsystem,
)
from code_factory.config import DEFAULT_BASE_COMMIT, FactoryPaths, TargetRepoPolicy


def _empty_inventory() -> TestInventory:
    return TestInventory(
        total_files=0,
        pytest_files=0,
        typing_files=0,
        test_files=[],
        collected_total=0,
        selected_default_count=0,
        deselected_default_count=0,
        selected_node_ids=[],
        collection_command="unit_test_stub",
    )


def _create_synthetic_click_repo(tmp_path: Path) -> tuple[FactoryPaths, TargetRepoPolicy]:
    repo = tmp_path / "click_synth"
    pkg = repo / "src" / "click"
    tests_dir = repo / "tests"
    pkg.mkdir(parents=True)
    tests_dir.mkdir(parents=True)

    (repo / "pyproject.toml").write_text(
        """
[project]
name = "click"
version = "9.9.9"
requires-python = ">=3.10"
dependencies = []

[build-system]
requires = ["flit_core>=3.11,<4"]
build-backend = "flit_core.buildapi"

[tool.pytest.ini_options]
testpaths = ["tests"]
filterwarnings = ["error"]
addopts = "-m 'not stress'"

[tool.mypy]
strict = true

[tool.ruff.lint]
select = ["E", "F"]
""",
        encoding="utf-8",
    )
    (repo / "CHANGES.md").write_text(
        "## Version 9.9.9\n\nReleased 2026-01-01\n\n- Added ExampleWidget.\n",
        encoding="utf-8",
    )
    (pkg / "__init__.py").write_text(
        '"""Synthetic click package."""\nfrom .core import Widget as Widget\n',
        encoding="utf-8",
    )
    (pkg / "core.py").write_text(
        '''"""Core runtime."""
import typing as t

if t.TYPE_CHECKING:
    import json

DEFAULT_LIMIT = 10

class Widget:
    """Widget class."""
    kind: str = "base"

    def run(self, name: str, count: int = 1) -> str:
        import shlex
        return shlex.quote(name) * count

def helper(flag: bool = False) -> None:
    """Helper doc."""
    return None
''',
        encoding="utf-8",
    )
    (tests_dir / "test_imports.py").write_text(
        """WIN = False
ALLOWED_IMPORTS = {"typing", "os"}
if WIN:
    ALLOWED_IMPORTS.update({"msvcrt"})
""",
        encoding="utf-8",
    )
    (tests_dir / "test_info_dict.py").write_text(
        "def test_x():\n    return click.Widget\n", encoding="utf-8"
    )

    subprocess.run(["git", "-C", str(repo), "init"], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.name", "Test"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(repo), "config", "user.email", "t@example.com"],
        check=True,
        capture_output=True,
    )
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-m", "synth"],
        check=True,
        capture_output=True,
    )
    subprocess.run(["git", "-C", str(repo), "tag", "9.9.9"], check=True, capture_output=True)
    sha = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()

    paths = FactoryPaths(
        root_dir=tmp_path,
        repo_dir=repo,
        click_python=tmp_path / "python",
        workspace_dir=tmp_path,
        pytest_cache_dir=tmp_path / "cache",
        pytest_tmp_dir=tmp_path / "tmp",
        analysis_output_dir=tmp_path / "out",
    )
    policy = TargetRepoPolicy(
        repo_url="https://github.com/pallets/click",
        expected_tag="9.9.9",
        base_commit=sha,
    )
    return paths, policy


def test_classify_module_subsystem_known_and_fallback() -> None:
    assert classify_module_subsystem("click.core") == "core_runtime"
    assert classify_module_subsystem("click.shell_completion") == "shell_completion"
    assert classify_module_subsystem("click._something_new") == "internal"


def test_analyze_synthetic_repository_scopes_imports_and_symbols(tmp_path: Path) -> None:
    paths, policy = _create_synthetic_click_repo(tmp_path)
    profile = analyze_repository(
        paths, policy, _empty_inventory(), check_remote=False, check_tag=True
    )

    assert profile.pyproject.version == "9.9.9"
    assert profile.invariants.allowed_top_level_imports == ["os", "typing"]
    assert profile.invariants.win_allowed_top_level_imports == ["msvcrt"]
    assert profile.invariants.root_reexports == {"Widget": "click.core.Widget"}
    assert len(profile.changes_history) == 1
    assert profile.changes_history[0].bullets == ["Added ExampleWidget."]

    core = profile.find_module("click.core")
    assert core is not None
    assert core.external_stdlib_imports_top_level == ["typing"]
    assert core.external_stdlib_imports_deferred == ["shlex"]
    assert "json" not in core.external_stdlib_imports_top_level
    assert profile.parameter_exists("click.core", "Widget.run", "count") is True
    assert profile.parameter_exists("click.core", "Widget.run", "aliases") is False
    assert profile.parameter_exists("click.core", "helper", "flag") is True


def test_live_click_repository_analysis_extracts_all_17_modules() -> None:
    paths = FactoryPaths.from_root()
    policy = TargetRepoPolicy()
    profile = analyze_repository(paths, policy, _empty_inventory())

    assert profile.integrity.head_commit == DEFAULT_BASE_COMMIT
    assert len(profile.modules) == 17
    assert profile.pyproject.version == "8.5.1"
    assert profile.pyproject.requires_python == ">=3.10"
    assert "json" not in profile.invariants.allowed_top_level_imports
    assert "custom_version_option" in profile.invariants.root_reexports
    assert profile.class_by_name("click.core", "Command") is not None
    assert profile.class_by_name("click.shell_completion", "PowerShellComplete") is not None
    assert len(profile.subsystem_edges) > 0
