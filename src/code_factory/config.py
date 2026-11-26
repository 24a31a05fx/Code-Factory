"""Static configuration policies and workspace path resolution."""

from __future__ import annotations

import os
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_validator

DEFAULT_REPO_URL = "https://github.com/pallets/click"
DEFAULT_EXPECTED_TAG = "8.5.1"
DEFAULT_BASE_COMMIT = "cf19179e8e2fd54c601378cec9e0d21bb12b6fb1"
SHA1_HEX_RE = re.compile(r"^[0-9a-f]{40}$")


def normalize_repo_url(url: str) -> str:
    """Normalize a Git remote URL for deterministic equality checks."""
    cleaned = url.strip().rstrip("/")
    if cleaned.endswith(".git"):
        cleaned = cleaned[:-4]
    return cleaned.lower()


class TargetRepoPolicy(BaseModel):
    """Immutable pinning policy for the approved target repository."""

    model_config = ConfigDict(frozen=True)

    repo_url: str = DEFAULT_REPO_URL
    expected_tag: str = DEFAULT_EXPECTED_TAG
    base_commit: str = DEFAULT_BASE_COMMIT

    @field_validator("repo_url")
    @classmethod
    def _validate_repo_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("repo_url must be a non-empty Git URL.")
        return cleaned

    @field_validator("base_commit")
    @classmethod
    def _validate_base_commit(cls, value: str) -> str:
        lowered = value.strip().lower()
        if not SHA1_HEX_RE.fullmatch(lowered):
            raise ValueError(
                f"base_commit must be a full 40-character hex SHA, got {value!r}."
            )
        return lowered


class FactoryPaths(BaseModel):
    """Resolved directories and tool executables within the factory workspace."""

    model_config = ConfigDict(frozen=True)

    root_dir: Path
    repo_dir: Path
    click_python: Path
    workspace_dir: Path
    pytest_cache_dir: Path
    pytest_tmp_dir: Path
    analysis_output_dir: Path

    @classmethod
    def from_root(cls, root_dir: Path | None = None) -> FactoryPaths:
        """Build default workspace paths relative to the factory repository root."""
        resolved_root = (
            root_dir.resolve()
            if root_dir is not None
            else Path(__file__).resolve().parents[2]
        )
        workspace_dir = resolved_root / "workspace"
        click_venv = workspace_dir / "venvs" / "click"
        python_rel = (
            Path("Scripts/python.exe") if os.name == "nt" else Path("bin/python")
        )
        return cls(
            root_dir=resolved_root,
            repo_dir=resolved_root / "repositories" / "click",
            click_python=click_venv / python_rel,
            workspace_dir=workspace_dir,
            pytest_cache_dir=workspace_dir / "pytest_cache",
            pytest_tmp_dir=workspace_dir / "pytest_tmp",
            analysis_output_dir=workspace_dir / "analysis",
        )
