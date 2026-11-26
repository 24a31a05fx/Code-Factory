"""Deterministic syntax, manifest, and independence validation for feature tests."""

from __future__ import annotations

import ast
from collections.abc import Sequence

from code_factory.analyzer.models import RepoProfile
from code_factory.synthesis.models import TaskSpecification

_FORBIDDEN_TEST_IMPORTS: frozenset[str] = frozenset(
    {
        "patch_generator",
        "code_factory",
        "click_patches",
    }
)
_FORBIDDEN_LITERALS: tuple[str, ...] = (
    "solution.patch",
    "/solution/",
    "diff --git",
    "upstream_checksums.json",
)
_SUSPICIOUS_SOURCE_FUNCS: frozenset[str] = frozenset({"getsource", "getfile", "getsourcelines"})


def extract_test_node_ids(test_filename: str, test_source: str) -> list[str]:
    """Parse top-level pytest `test_*` functions into node IDs."""
    tree = ast.parse(test_source, filename=test_filename)
    node_ids: list[str] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
            "test_"
        ):
            node_ids.append(f"tests/{test_filename}::{node.name}")
    return node_ids


def select_pass_to_pass_ids(
    profile: RepoProfile, relevant_files: Sequence[str]
) -> list[str]:
    """Filter RepoProfile baseline node IDs to relevant regression files."""
    relevant_set = set(relevant_files)
    return [
        node_id
        for node_id in profile.tests.selected_node_ids
        if node_id.split("::", 1)[0] in relevant_set
    ]


def _node_import_error(node: ast.AST) -> str | None:
    if isinstance(node, ast.Import):
        bad = next(
            (a.name for a in node.names if a.name.split(".")[0] in _FORBIDDEN_TEST_IMPORTS),
            None,
        )
        return f"Feature test imports forbidden module {bad!r}." if bad else None
    if isinstance(node, ast.ImportFrom) and node.module:
        top = node.module.split(".")[0]
        if top in _FORBIDDEN_TEST_IMPORTS or node.module in _FORBIDDEN_TEST_IMPORTS:
            return f"Feature test imports forbidden module {node.module!r}."
    return None


def _node_leak_error(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        lower = node.value.lower()
        marker = next((m for m in _FORBIDDEN_LITERALS if m in lower), None)
        if marker:
            return f"Feature test references forbidden artifact marker {marker!r}."
    if isinstance(node, ast.Attribute) and node.attr in _SUSPICIOUS_SOURCE_FUNCS:
        return f"Feature test inspects implementation source via {node.attr!r}."
    return None


def _check_imports_and_strings(tree: ast.AST) -> list[str]:
    errors: list[str] = []
    for node in ast.walk(tree):
        imp_err = _node_import_error(node)
        if imp_err:
            errors.append(imp_err)
        leak_err = _node_leak_error(node)
        if leak_err:
            errors.append(leak_err)
    return errors


def _node_referenced_symbols(node: ast.AST, forbidden: set[str]) -> list[str]:
    if isinstance(node, ast.Name) and node.id in forbidden:
        return [node.id]
    if isinstance(node, ast.Attribute) and node.attr in forbidden:
        return [node.attr]
    if isinstance(node, ast.ImportFrom):
        return [a.name for a in node.names if a.name in forbidden]
    return []


def _check_forbidden_symbols(tree: ast.AST, forbidden_symbols: Sequence[str]) -> list[str]:
    if not forbidden_symbols:
        return []
    forbidden = set(forbidden_symbols)
    referenced: set[str] = set()
    for node in ast.walk(tree):
        referenced.update(_node_referenced_symbols(node, forbidden))
    if not referenced:
        return []
    return [
        f"Feature test depends directly on patch-internal private symbol(s): {sorted(referenced)}."
    ]


def validate_feature_tests_candidate(
    *,
    test_filename: str,
    test_source: str,
    spec: TaskSpecification,
    forbidden_symbols: Sequence[str] = (),
) -> tuple[bool, list[str], list[str]]:
    """Validate syntax, node IDs, filename safety, and black-box patch independence."""
    del spec
    if (
        not test_filename.startswith("test_")
        or not test_filename.endswith(".py")
        or "/" in test_filename
        or "\\" in test_filename
        or ".." in test_filename
    ):
        return False, [], [f"Unsafe or non-pytest test_filename {test_filename!r}."]

    if not test_source.strip():
        return False, [], ["Feature test source is empty."]

    try:
        tree = ast.parse(test_source, filename=test_filename)
    except SyntaxError as exc:
        return False, [], [f"Feature test syntax error in {test_filename!r}: {exc}"]

    errors = _check_imports_and_strings(tree)
    errors.extend(_check_forbidden_symbols(tree, forbidden_symbols))

    node_ids = extract_test_node_ids(test_filename, test_source)
    if not node_ids:
        errors.append(f"Feature test file {test_filename!r} defines zero `test_*` functions.")

    return not errors, node_ids, errors
