"""Unit tests for pytest structure scanner and node ID collector."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from code_factory.analyzer import test_analyzer
from code_factory.config import FactoryPaths


def _create_synthetic_tests(tmp_path: Path) -> FactoryPaths:
    repo = tmp_path / "repo"
    (repo / "src" / "click").mkdir(parents=True)
    (repo / "tests" / "test_types").mkdir(parents=True)
    (repo / "tests" / "typing").mkdir(parents=True)
    (repo / "src" / "click" / "types.py").write_text("x = 1\n", encoding="utf-8")

    (repo / "tests" / "conftest.py").write_text(
        "import pytest\nfrom click.testing import CliRunner\n", encoding="utf-8"
    )
    (repo / "tests" / "test_formatting.py").write_text(
        "import click.formatting\ndef test_help():\n    assert True\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_types" / "test_Choice.py").write_text(
        "import click.types\nimport pytest\n"
        "@pytest.mark.stress\ndef test_choice():\n    assert True\n",
        encoding="utf-8",
    )
    (repo / "tests" / "typing" / "typing_options.py").write_text(
        "import click\n", encoding="utf-8"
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
        ["git", "-C", str(repo), "commit", "-m", "tests"],
        check=True,
        capture_output=True,
    )

    fake_py = tmp_path / "python.exe"
    fake_py.write_text("", encoding="utf-8")

    return FactoryPaths(
        root_dir=tmp_path,
        repo_dir=repo,
        click_python=fake_py,
        workspace_dir=tmp_path / "ws",
        pytest_cache_dir=tmp_path / "ws" / "cache",
        pytest_tmp_dir=tmp_path / "ws" / "tmp",
        analysis_output_dir=tmp_path / "ws" / "analysis",
    )


def test_analyze_test_suite_static_structure_only(tmp_path: Path) -> None:
    paths = _create_synthetic_tests(tmp_path)
    inventory = test_analyzer.analyze_test_suite(paths, collect_nodes=False)

    assert inventory.total_files == 4
    assert inventory.pytest_files == 2
    assert inventory.typing_files == 1
    assert inventory.collected_total == 0
    by_path = {f.relative_path: f for f in inventory.test_files}
    assert by_path["tests/conftest.py"].category == "conftest"
    assert by_path["tests/test_formatting.py"].target_subsystems == ["formatting"]
    assert by_path["tests/test_types/test_Choice.py"].has_stress_marker is True
    assert "parameter_types" in by_path["tests/test_types/test_Choice.py"].target_subsystems


def test_analyze_test_suite_parses_collect_only_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _create_synthetic_tests(tmp_path)

    def _fake_collect(
        repo_dir: Path, python_exe: Path, pytest_cache_dir: Path
    ) -> tuple[str, str]:
        stdout = "\n".join(
            [
                "tests/test_formatting.py::test_help",
                "tests/test_types/test_Choice.py::test_choice",
                "",
                "102 tests collected, 100 deselected, 2 selected in 0.12s",
            ]
        )
        return stdout, "python -m pytest --collect-only -q"

    monkeypatch.setattr(test_analyzer, "_run_pytest_collect_only", _fake_collect)
    inventory = test_analyzer.analyze_test_suite(paths, collect_nodes=True)

    assert inventory.collected_total == 102
    assert inventory.deselected_default_count == 100
    assert inventory.selected_default_count == 2
    assert inventory.selected_node_ids == [
        "tests/test_formatting.py::test_help",
        "tests/test_types/test_Choice.py::test_choice",
    ]
    assert inventory.coverage_by_subsystem["formatting"] == 1
    assert inventory.coverage_by_subsystem["parameter_types"] == 1


def test_live_click_test_inventory_matches_expected_baseline_counts() -> None:
    paths = FactoryPaths.from_root()
    inventory = test_analyzer.analyze_test_suite(paths, collect_nodes=True)

    assert inventory.collected_total == 33459
    assert inventory.deselected_default_count == 31000
    assert inventory.selected_default_count == 2459
    assert len(inventory.selected_node_ids) == 2459
    assert inventory.typing_files == 12
    assert "tests/test_imports.py::test_light_imports" in inventory.selected_node_ids
