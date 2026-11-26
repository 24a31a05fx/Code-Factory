"""Unit and integrity tests for factory configuration and Git verification."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from code_factory.config import (
    DEFAULT_BASE_COMMIT,
    DEFAULT_EXPECTED_TAG,
    DEFAULT_REPO_URL,
    FactoryPaths,
    TargetRepoPolicy,
    normalize_repo_url,
)
from code_factory.git_ops import (
    RepoIntegrityError,
    read_git_log_at_or_before_head,
    verify_repository_integrity,
)


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _init_temp_repo(tmp_path: Path, remote_url: str = DEFAULT_REPO_URL) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "Tester")
    _git(repo, "config", "user.email", "tester@example.com")
    (repo / "hello.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", "hello.py")
    _git(repo, "commit", "-m", "initial")
    _git(repo, "tag", "1.0.0")
    _git(repo, "remote", "add", "origin", remote_url)
    sha = _git(repo, "rev-parse", "HEAD")
    return repo, sha


def test_normalize_repo_url_handles_git_suffix_and_trailing_slash() -> None:
    assert normalize_repo_url("https://github.com/pallets/click.git/") == (
        "https://github.com/pallets/click"
    )


def test_policy_rejects_short_or_non_hex_sha() -> None:
    with pytest.raises(ValueError, match="40-character"):
        TargetRepoPolicy(base_commit="abc123")
    with pytest.raises(ValueError, match="40-character"):
        TargetRepoPolicy(base_commit="z" * 40)


def test_verify_repository_integrity_accepts_clean_matching_repo(tmp_path: Path) -> None:
    repo, sha = _init_temp_repo(tmp_path)
    policy = TargetRepoPolicy(expected_tag="1.0.0", base_commit=sha)
    report = verify_repository_integrity(repo, policy)
    assert report.head_commit == sha
    assert report.is_clean is True
    assert "1.0.0" in report.checked_out_tags


def test_verify_repository_integrity_refuses_dirty_repo(tmp_path: Path) -> None:
    repo, sha = _init_temp_repo(tmp_path)
    (repo / "hello.py").write_text("x = 2\n", encoding="utf-8")
    policy = TargetRepoPolicy(expected_tag="1.0.0", base_commit=sha)
    with pytest.raises(RepoIntegrityError, match="modified repository"):
        verify_repository_integrity(repo, policy)


def test_verify_repository_integrity_refuses_wrong_commit_and_wrong_remote(
    tmp_path: Path,
) -> None:
    repo, sha = _init_temp_repo(tmp_path, remote_url="https://github.com/other/repo")
    wrong_remote_policy = TargetRepoPolicy(expected_tag="1.0.0", base_commit=sha)
    with pytest.raises(RepoIntegrityError, match="Origin URL mismatch"):
        verify_repository_integrity(repo, wrong_remote_policy)

    other_sha = "0" * 40
    wrong_sha_policy = TargetRepoPolicy(expected_tag="1.0.0", base_commit=other_sha)
    with pytest.raises(RepoIntegrityError, match="wrong commit"):
        verify_repository_integrity(repo, wrong_sha_policy, check_remote=False)


def test_read_git_log_at_or_before_head(tmp_path: Path) -> None:
    repo, sha = _init_temp_repo(tmp_path)
    commits = read_git_log_at_or_before_head(repo, max_count=5)
    assert len(commits) == 1
    assert commits[0].sha == sha
    assert commits[0].subject == "initial"


def test_live_click_repo_integrity_matches_pinned_baseline() -> None:
    paths = FactoryPaths.from_root()
    policy = TargetRepoPolicy()
    report = verify_repository_integrity(paths.repo_dir, policy)
    assert report.head_commit == DEFAULT_BASE_COMMIT
    assert DEFAULT_EXPECTED_TAG in report.checked_out_tags
    assert report.is_clean is True
