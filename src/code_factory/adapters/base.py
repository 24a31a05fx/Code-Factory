"""Layer B repository-adapter protocol and reusable Git baseline helpers."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Protocol

from code_factory.analyzer.models import RepoProfile
from code_factory.config import FactoryPaths, TargetRepoPolicy
from code_factory.ideation.models import FeatureCandidate
from code_factory.synthesis.models import (
    FeatureTestBundle,
    ReferencePatch,
    StageCValidationReport,
    TaskSpecification,
)


def read_git_blob(repo_dir: Path, base_commit: str, rel_path: str) -> str:
    """Read exact UTF-8 blob contents for rel_path at pinned base_commit."""
    result = subprocess.run(
        ["git", "-C", str(repo_dir), "cat-file", "blob", f"{base_commit}:{rel_path}"],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        err = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(
            f"Unable to read {base_commit}:{rel_path} from {repo_dir}: {err}"
        )
    return result.stdout.decode("utf-8")


class RepositoryAdapter(Protocol):
    """Repository-specific knowledge boundary separating Click details from core engine."""

    adapter_id: str

    def analyze_repository(
        self,
        paths: FactoryPaths,
        policy: TargetRepoPolicy,
        *,
        collect_nodes: bool = True,
    ) -> RepoProfile:
        """Analyze checked-out repository at pinned commit into structured RepoProfile."""
        ...

    def discover_candidates(
        self, profile: RepoProfile, repo_dir: Path
    ) -> list[FeatureCandidate]:
        """Discover repository-specific net-new feature candidates grounded in RepoProfile."""
        ...

    def mandatory_regression_files(self) -> tuple[str, ...]:
        """Return upstream invariant test files required on every task package."""
        ...

    def run_sandbox_verification(
        self,
        spec: TaskSpecification,
        patch: ReferencePatch,
        tests_bundle: FeatureTestBundle,
        paths: FactoryPaths,
        *,
        verify_full_suite: bool = True,
    ) -> tuple[StageCValidationReport, list[str], list[str]]:
        """Verify baseline FAIL + patched PASS execution inside isolated sandbox."""
        ...
