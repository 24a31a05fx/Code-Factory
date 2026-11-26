"""Deterministic safety, AST syntax, and git-apply validation for synthesized patches."""

from __future__ import annotations

import ast
import difflib
import re
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path

from code_factory.adapters.base import read_git_blob

_DIFF_HEADER_RE = re.compile(r"^diff --git a/(\S+) b/(\S+)$", re.MULTILINE)


def extract_diff_paths(patch_text: str) -> list[str]:
    """Extract target file paths declared in `diff --git a/... b/...` headers."""
    paths: list[str] = []
    for _a_path, b_path in _DIFF_HEADER_RE.findall(patch_text):
        cleaned = b_path.strip().replace("\\", "/")
        if cleaned not in paths:
            paths.append(cleaned)
    return paths


def _init_temp_git_repo(tmp_path: Path, files: dict[str, str]) -> None:
    for rel_path, content in files.items():
        dest = tmp_path / rel_path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8", newline="\n")
    for args in (
        ["git", "init", "-q"],
        ["git", "config", "core.autocrlf", "false"],
        ["git", "config", "user.email", "verify@example.invalid"],
        ["git", "config", "user.name", "Verifier"],
        ["git", "add", "."],
        ["git", "commit", "-q", "-m", "base"],
    ):
        subprocess.run(args, cwd=tmp_path, check=True, capture_output=True)


def verify_patch_in_temp_repo(
    originals: dict[str, str],
    patch_text: str,
    *,
    apply_and_parse_py: bool = False,
) -> tuple[bool, list[str]]:
    """Test `git apply --check` and optionally parse modified Python files after apply."""
    errors: list[str] = []
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        _init_temp_git_repo(tmp_path, originals)
        patch_file = tmp_path / "candidate.patch"
        normalized = patch_text.replace("\r\n", "\n")
        patch_file.write_text(normalized, encoding="utf-8", newline="\n")

        check_res = subprocess.run(
            ["git", "apply", "--check", str(patch_file)],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
        if check_res.returncode != 0:
            detail = (check_res.stderr or check_res.stdout).strip()
            return False, [f"`git apply --check` failed: {detail}"]

        if apply_and_parse_py:
            subprocess.run(
                ["git", "apply", str(patch_file)],
                cwd=tmp_path,
                check=True,
                capture_output=True,
            )
            for rel_path in originals:
                target = tmp_path / rel_path
                if target.suffix == ".py" and target.is_file():
                    try:
                        ast.parse(target.read_text(encoding="utf-8"), filename=rel_path)
                    except SyntaxError as exc:
                        errors.append(f"Patched file {rel_path!r} failed syntax check: {exc}")
    return not errors, errors


def build_unified_diff_for_updates(
    originals: dict[str, str],
    updated: dict[str, str],
    *,
    ordered_files: Sequence[str] | None = None,
) -> str:
    """Create unified git diff chunks from unmodified originals and updated sources."""
    diff_chunks: list[str] = []
    targets = list(ordered_files) if ordered_files is not None else sorted(updated)
    for rel_path in targets:
        new_source = updated[rel_path]
        if rel_path.endswith(".py"):
            ast.parse(new_source, filename=rel_path)
        old_lines = originals[rel_path].splitlines(keepends=True)
        new_lines = new_source.splitlines(keepends=True)
        hunk_lines = list(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=f"a/{rel_path}",
                tofile=f"b/{rel_path}",
                n=3,
            )
        )
        if not hunk_lines:
            raise ValueError(f"Patch builder produced zero diff for {rel_path!r}.")
        diff_chunks.append(f"diff --git a/{rel_path} b/{rel_path}\n" + "".join(hunk_lines))

    patch_text = "".join(diff_chunks)
    if patch_text and not patch_text.endswith("\n"):
        patch_text += "\n"
    return patch_text


def _validate_single_patch_path(path: str, allowed_set: set[str]) -> list[str]:
    errors: list[str] = []
    if path.startswith("tests/") or "/tests/" in path or path.startswith(".git"):
        errors.append(f"Patch must not modify test or git files: {path!r}.")
    if allowed_set and path not in allowed_set:
        errors.append(f"Unexpected file {path!r} outside {sorted(allowed_set)}.")
    return errors


def _check_patch_paths(
    diff_paths: list[str],
    declared_modified_files: Sequence[str],
    allowed_modules: Sequence[str],
) -> tuple[set[str], list[str]]:
    errors: list[str] = []
    allowed_set = {p.strip().replace("\\", "/") for p in allowed_modules}
    declared_set = {p.strip().replace("\\", "/") for p in declared_modified_files}
    if not declared_set:
        errors.append("No modified files declared in patch metadata.")

    for path in sorted(set(diff_paths) | declared_set):
        errors.extend(_validate_single_patch_path(path, allowed_set))
    if set(diff_paths) != declared_set:
        errors.append(
            f"Diff headers {sorted(diff_paths)} mismatch {sorted(declared_set)}."
        )
    return declared_set, errors


def validate_patch_candidate(
    *,
    repo_dir: Path,
    base_commit: str,
    allowed_modules: Sequence[str],
    patch_text: str,
    declared_modified_files: Sequence[str],
) -> tuple[bool, list[str]]:
    """Verify patch structure, file boundaries, AST validity, and clean base apply."""
    if not patch_text.strip():
        return False, ["Patch text is empty."]
    diff_paths = extract_diff_paths(patch_text)
    if not diff_paths:
        return False, ["Patch contains no `diff --git a/... b/...` file headers."]

    declared_set, errors = _check_patch_paths(diff_paths, declared_modified_files, allowed_modules)
    if errors:
        return False, errors

    originals = {rel: read_git_blob(repo_dir, base_commit, rel) for rel in sorted(declared_set)}
    return verify_patch_in_temp_repo(originals, patch_text, apply_and_parse_py=True)
