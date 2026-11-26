"""Target repository adapters."""

from code_factory.adapters.click_adapter import (
    StageCValidationError,
    check_docker_ready,
    collect_linux_passing_p2p_by_file,
    default_stage_c_image_tag,
    ensure_stage_c_image,
    run_stage_c_dual_execution,
)

__all__ = [
    "StageCValidationError",
    "check_docker_ready",
    "collect_linux_passing_p2p_by_file",
    "default_stage_c_image_tag",
    "ensure_stage_c_image",
    "run_stage_c_dual_execution",
]
