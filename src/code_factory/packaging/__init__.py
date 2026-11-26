"""Harbor 0.25.0 package assembly and Phase 4 schema/integrity verification."""

from code_factory.packaging.harbor_builder import (
    PackagingError,
    build_task_package,
    compute_upstream_test_checksums,
    to_harbor_f2p_node_id,
)
from code_factory.packaging.models import (
    DockerImageBuildResult,
    HarborPackagePaths,
    Phase4ReportData,
    TaskPackageValidationResult,
)
from code_factory.packaging.schema_validator import (
    run_harbor_lint,
    validate_phase4_output,
    validate_task_package,
    verify_patch_applies_to_fresh_base,
)

__all__ = [
    "DockerImageBuildResult",
    "HarborPackagePaths",
    "PackagingError",
    "Phase4ReportData",
    "TaskPackageValidationResult",
    "build_task_package",
    "compute_upstream_test_checksums",
    "run_harbor_lint",
    "to_harbor_f2p_node_id",
    "validate_phase4_output",
    "validate_task_package",
    "verify_patch_applies_to_fresh_base",
]
