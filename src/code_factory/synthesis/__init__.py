"""Synthesis package exporting decoupled Stage A, B1, and B2 generators."""

from code_factory.synthesis.models import (
    FeatureTestBundle,
    Phase3ReportData,
    PytestRunSummary,
    ReferencePatch,
    StageCValidationReport,
    SynthesizedTaskResult,
    TaskSpecification,
)
from code_factory.synthesis.patch_generator import (
    PatchGenerationError,
    generate_reference_patch,
)
from code_factory.synthesis.spec_generator import generate_task_specification
from code_factory.synthesis.test_generator import generate_feature_tests

__all__ = [
    "FeatureTestBundle",
    "PatchGenerationError",
    "Phase3ReportData",
    "PytestRunSummary",
    "ReferencePatch",
    "StageCValidationReport",
    "SynthesizedTaskResult",
    "TaskSpecification",
    "generate_feature_tests",
    "generate_reference_patch",
    "generate_task_specification",
]
