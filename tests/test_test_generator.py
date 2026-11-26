"""Unit tests for Stage B2 decoupled test_generator and strict patch isolation."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from code_factory.config import FactoryPaths
from code_factory.phase2_runner import run_phase2_analysis
from code_factory.phase3_runner import SHORTLIST_SLUGS
from code_factory.strategies.base import StrategyNotFoundError
from code_factory.synthesis.spec_generator import generate_task_specification
from code_factory.synthesis.test_generator import generate_feature_tests


def test_test_generator_module_is_strictly_isolated_from_patches() -> None:
    paths = FactoryPaths.from_root()
    test_side_paths = [
        Path(paths.root_dir) / "src" / "code_factory" / "synthesis" / "test_generator.py",
        Path(paths.root_dir) / "src" / "code_factory" / "strategies" / "generic_tests.py",
        Path(paths.root_dir) / "src" / "code_factory" / "strategies" / "click_tests.py",
        Path(paths.root_dir) / "src" / "code_factory" / "strategies" / "test_validator.py",
        Path(paths.root_dir) / "src" / "code_factory" / "strategies" / "test_defaults.py",
    ]
    forbidden = {
        "patch_generator",
        "code_factory.synthesis.patch_generator",
        "click_patches",
        "code_factory.strategies.click_patches",
        "generic_patches",
        "code_factory.strategies.generic_patches",
        "patch_validator",
        "code_factory.strategies.patch_validator",
        "ReferencePatch",
        "click_adapter",
        "phase3_runner",
    }
    for tg_path in test_side_paths:
        tree = ast.parse(tg_path.read_text(encoding="utf-8"), filename=str(tg_path))
        imported_names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_names.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_names.add(node.module)
                for alias in node.names:
                    imported_names.add(alias.name)
        assert imported_names.isdisjoint(forbidden), f"{tg_path.name}: {imported_names & forbidden}"


def test_generate_feature_tests_for_all_shortlist_tasks() -> None:
    paths = FactoryPaths.from_root()
    phase2 = run_phase2_analysis(paths, collect_nodes=False, write_artifacts=False)
    profile = phase2.repo_profile
    synthetic_nodes = [
        "tests/test_imports.py::test_light_imports",
        "tests/test_info_dict.py::test_info_dict",
        "tests/test_commands.py::test_other_command",
        "tests/test_termui.py::test_progressbar_init_exceptions",
        "tests/test_compat.py::test_should_strip_ansi",
        "tests/test_testing.py::test_with_color",
    ]
    seeded_profile = profile.model_copy(
        update={
            "tests": profile.tests.model_copy(
                update={"selected_node_ids": synthetic_nodes}
            )
        }
    )
    by_slug = {item.candidate.slug: item.candidate for item in phase2.evaluated_candidates}

    for slug in SHORTLIST_SLUGS:
        spec = generate_task_specification(by_slug[slug], seeded_profile)
        bundle = generate_feature_tests(spec, seeded_profile)

        ast.parse(bundle.test_source, filename=bundle.test_filename)
        assert bundle.fail_to_pass_ids
        assert all(
            nid.startswith(f"tests/{bundle.test_filename}::test_")
            for nid in bundle.fail_to_pass_ids
        )
        assert "tests/test_imports.py" in bundle.relevant_pass_to_pass_files
        assert "tests/test_info_dict.py" in bundle.relevant_pass_to_pass_files
        assert "tests/test_imports.py::test_light_imports" in bundle.pass_to_pass_ids

    with pytest.raises(StrategyNotFoundError):
        generate_feature_tests(spec.model_copy(update={"slug": "missing-slug"}), seeded_profile)
