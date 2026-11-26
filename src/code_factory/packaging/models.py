"""Pydantic models for Harbor 0.25.0 packaging and Phase 4 static/build validation."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class HarborPackagePaths(BaseModel):
    """Exact generated paths inside one Harbor 0.25.0 task directory."""

    model_config = ConfigDict(frozen=True)

    slug: str
    task_dir: Path
    instruction_path: Path
    task_toml_path: Path
    agent_dockerfile_path: Path
    solve_sh_path: Path
    solution_patch_path: Path
    verifier_dockerfile_path: Path
    test_sh_path: Path
    grade_py_path: Path
    fail_to_pass_path: Path
    pass_to_pass_path: Path
    upstream_checksums_path: Path
    feature_test_path: Path


class DockerImageBuildResult(BaseModel):
    """Outcome of building an individual task container image."""

    model_config = ConfigDict(frozen=True)

    role: str
    image_tag: str
    context_dir: str
    exit_code: int
    succeeded: bool
    output_tail: str = ""


class TaskPackageValidationResult(BaseModel):
    """Full automated Phase 4 check results for a single Harbor task package."""

    model_config = ConfigDict(frozen=True)

    slug: str
    task_dir: str
    base_commit: str
    required_files_present: bool
    lf_line_endings_ok: bool
    toml_schema_valid: bool
    harbor_is_valid_dir: bool
    harbor_lint_exit_code: int
    harbor_lint_findings: list[str] = Field(default_factory=list)
    fail_to_pass_count: int
    pass_to_pass_count: int
    manifests_valid_and_disjoint: bool
    manifests_complete: bool
    patch_applies_to_fresh_base: bool
    spec_and_tests_match_phase3: bool
    anti_leakage_ok: bool
    cross_task_isolated: bool
    docker_builds: list[DockerImageBuildResult] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    passed: bool


class Phase4ReportData(BaseModel):
    """Aggregated Phase 4 packaging and validation results across all 5 Harbor tasks."""

    model_config = ConfigDict(frozen=True)

    base_commit: str
    repo_url: str
    output_tasks_dir: str
    exact_five_task_dirs: bool
    task_slugs: list[str] = Field(default_factory=list)
    packages: list[HarborPackagePaths] = Field(default_factory=list)
    validations: list[TaskPackageValidationResult] = Field(default_factory=list)
    click_repo_clean: bool
    click_head_commit: str
    all_passed: bool
