"""Stage B2 independent black-box feature pytest facade (isolated from patch modules)."""

from __future__ import annotations

from code_factory.analyzer.models import RepoProfile
from code_factory.ideation.llm_client import LLMClient
from code_factory.strategies.base import StrategyRegistry
from code_factory.strategies.test_defaults import register_default_test_strategies
from code_factory.synthesis.models import FeatureTestBundle, TaskSpecification


def _default_test_registry() -> StrategyRegistry:
    registry = StrategyRegistry()
    return register_default_test_strategies(registry, include_click_curated=True)


def generate_feature_tests(
    spec: TaskSpecification,
    profile: RepoProfile,
    llm_client: LLMClient | None = None,
    *,
    registry: StrategyRegistry | None = None,
    mandatory_regression_files: tuple[str, ...] = (
        "tests/test_imports.py",
        "tests/test_info_dict.py",
    ),
    allow_fallback: bool = True,
) -> FeatureTestBundle:
    """Generate independent black-box tests solely from TaskSpecification & RepoProfile."""
    active_registry = registry or _default_test_registry()
    strategy = active_registry.resolve_test_strategy(spec, profile)
    return strategy.synthesize_tests(
        spec,
        profile,
        mandatory_regression_files=mandatory_regression_files,
        llm_client=llm_client,
        allow_fallback=allow_fallback,
    )
