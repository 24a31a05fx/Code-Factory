"""Deterministic Git integrity checks and bounded history inspection."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_validator

from code_factory.config import SHA1_HEX_RE, TargetRepoPolicy, normalize_repo_url


class RepoIntegrityError(RuntimeError):
    """Raised when repository path, remote, base commit, tag, or cleanliness fails."""


class GitCommitSummary(BaseModel):
    """Commit summary inspected strictly at or before the pinned base commit."""

    model_config = ConfigDict(frozen=True)

    sha: str
    authored_date: str
    subject: str


class RepoIntegrityReport(BaseModel):
    """Verified repository state prior to deterministic analysis."""

    model_config = ConfigDict(frozen=True)

    repo_path: str
    origin_url: str | None
    head_commit: str
    checked_out_tags: list[str]
    is_clean: bool
    dirty_entries: list[str]
    verified_at_utc: str

    @field_validator("head_commit")
    @classmethod
    def _validate_sha(cls, value: str) -> str:
        if not SHA1_HEX_RE.fullmatch(value):
            raise ValueError(f"Invalid 40-char commit SHA: {value!r}")
        return value


def _run_git(repo_path: Path, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """Execute a read-only Git command inside repo_path without shell expansion."""
    return subprocess.run(
        ["git", "-C", str(repo_path), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def get_working_tree_status(repo_path: Path) -> list[str]:
    """Return non-empty `git status --porcelain` entries for repo_path."""
    result = _run_git(repo_path, ["status", "--porcelain"])
    if result.returncode != 0:
        raise RepoIntegrityError(
            f"Failed to query git status at {repo_path}: {result.stderr.strip()}"
        )
    return [line for line in result.stdout.splitlines() if line.strip()]


def assert_clean_worktree(repo_path: Path) -> None:
    """Ensure the repository working tree remains clean and unmodified."""
    dirty = get_working_tree_status(repo_path)
    if dirty:
        preview = "; ".join(dirty[:5])
        raise RepoIntegrityError(
            f"Refusing modified repository at {repo_path}: found dirty entries ({preview})"
        )


def verify_repository_integrity(
    repo_path: Path,
    policy: TargetRepoPolicy,
    *,
    check_remote: bool = True,
    check_tag: bool = True,
) -> RepoIntegrityReport:
    """Verify repository path, origin URL, pinned 40-char commit SHA, tag, and cleanliness."""
    resolved = repo_path.resolve()
    if not resolved.is_dir():
        raise RepoIntegrityError(f"Configured repository path does not exist: {resolved}")
    if not (resolved / ".git").exists():
        raise RepoIntegrityError(
            f"Configured repository path is not a Git repository: {resolved}"
        )

    inside_res = _run_git(resolved, ["rev-parse", "--is-inside-work-tree"])
    if inside_res.returncode != 0 or inside_res.stdout.strip() != "true":
        raise RepoIntegrityError(
            f"Configured path is not a valid Git work tree: {resolved}"
        )

    origin_res = _run_git(resolved, ["remote", "get-url", "origin"])
    origin_url = origin_res.stdout.strip() if origin_res.returncode == 0 else None
    if check_remote:
        if not origin_url:
            raise RepoIntegrityError(
                f"Repository at {resolved} has no configured 'origin' remote."
            )
        if normalize_repo_url(origin_url) != normalize_repo_url(policy.repo_url):
            raise RepoIntegrityError(
                f"Origin URL mismatch: expected {policy.repo_url!r}, got {origin_url!r}."
            )

    sha_res = _run_git(resolved, ["rev-parse", "--verify", "HEAD^{commit}"])
    if sha_res.returncode != 0:
        raise RepoIntegrityError(
            f"Could not resolve HEAD commit at {resolved}: {sha_res.stderr.strip()}"
        )
    head_commit = sha_res.stdout.strip().lower()
    if not SHA1_HEX_RE.fullmatch(head_commit):
        raise RepoIntegrityError(
            f"Resolved HEAD SHA is not a valid 40-char commit hash: {head_commit!r}"
        )
    if head_commit != policy.base_commit:
        raise RepoIntegrityError(
            f"Refusing to analyze wrong commit: expected {policy.base_commit}, "
            f"got {head_commit}."
        )

    tags_res = _run_git(resolved, ["tag", "--points-at", "HEAD"])
    if tags_res.returncode != 0:
        raise RepoIntegrityError(
            f"Failed to read tags at HEAD for {resolved}: {tags_res.stderr.strip()}"
        )
    tags = sorted(t.strip() for t in tags_res.stdout.splitlines() if t.strip())
    if check_tag and policy.expected_tag and policy.expected_tag not in tags:
        raise RepoIntegrityError(
            f"Expected tag {policy.expected_tag!r} at HEAD ({head_commit}), found {tags!r}."
        )

    dirty_entries = get_working_tree_status(resolved)
    if dirty_entries:
        preview = "; ".join(dirty_entries[:5])
        raise RepoIntegrityError(
            f"Refusing to analyze modified repository at {resolved}: dirty tree ({preview})"
        )

    return RepoIntegrityReport(
        repo_path=str(resolved),
        origin_url=origin_url,
        head_commit=head_commit,
        checked_out_tags=tags,
        is_clean=True,
        dirty_entries=[],
        verified_at_utc=datetime.now(UTC).isoformat(),
    )


def read_git_log_at_or_before_head(
    repo_path: Path, max_count: int = 30
) -> list[GitCommitSummary]:
    """Read bounded commit history strictly at or before HEAD (never future refs)."""
    result = _run_git(
        repo_path,
        [
            "log",
            f"-n{max_count}",
            "--date=short",
            "--format=%H%x1f%ad%x1f%s",
            "HEAD",
        ],
    )
    if result.returncode != 0:
        raise RepoIntegrityError(
            f"Failed to read git log at {repo_path}: {result.stderr.strip()}"
        )
    commits: list[GitCommitSummary] = []
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\x1f", 2)
        if len(parts) == 3:
            commits.append(
                GitCommitSummary(
                    sha=parts[0].strip(),
                    authored_date=parts[1].strip(),
                    subject=parts[2].strip(),
                )
            )
    return commits
