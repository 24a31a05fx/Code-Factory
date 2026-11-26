"""Pydantic models for Phase 5 Harbor NOP/Oracle trial execution and evidence reporting."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class HarborRunAttempt(BaseModel):
    """Single executed `harbor run` invocation with captured logs and parsed outcomes."""

    model_config = ConfigDict(frozen=True)

    slug: str
    mode: Literal["nop", "oracle"]
    command: str
    output_dir: str
    harbor_exit_code: int
    expected_reward: float
    actual_reward: float | None = None
    exception_type: str | None = None
    exception_message: str | None = None
    upstream_integrity_ok: bool = False
    p2p_total: int = 0
    p2p_passed: int = 0
    p2p_failed: int = 0
    p2p_skipped: int = 0
    p2p_missing: int = 0
    f2p_total: int = 0
    f2p_passed: int = 0
    f2p_failed: int = 0
    f2p_skipped: int = 0
    f2p_missing: int = 0
    job_result_path: str | None = None
    trial_result_path: str | None = None
    test_breakdown_path: str | None = None
    reward_file_path: str | None = None
    verifier_dir: str | None = None
    agent_dir: str | None = None
    passed: bool
    notes: list[str] = Field(default_factory=list)


class Phase5TaskSummary(BaseModel):
    """Combined NOP and Oracle Harbor validation status for one task slug."""

    model_config = ConfigDict(frozen=True)

    slug: str
    task_dir: str
    nop_run: HarborRunAttempt
    oracle_run: HarborRunAttempt
    passed: bool


class Phase5ReportData(BaseModel):
    """Complete machine-readable Phase 5 validation evidence bundle."""

    model_config = ConfigDict(frozen=True)

    repo_url: str
    base_commit: str
    harbor_version: str
    task_root: str
    harbor_runs_root: str
    evidence_root: str
    tasks: list[Phase5TaskSummary] = Field(default_factory=list)
    failed_attempts: list[HarborRunAttempt] = Field(default_factory=list)
    exact_five_packages_intact: bool
    all_harbor_lint_clean: bool
    all_manifests_and_patches_intact: bool
    click_repo_clean: bool
    click_head_commit: str
    all_passed: bool
