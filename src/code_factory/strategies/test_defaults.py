"""Patch-isolated default TestStrategy registry builder."""

from __future__ import annotations

from code_factory.strategies.base import StrategyRegistry, TestStrategy
from code_factory.strategies.click_tests import ClickCuratedTestStrategy
from code_factory.strategies.generic_tests import GenericLLMTestStrategy


def build_default_test_strategy() -> TestStrategy:
    """Return reusable test strategy with isolated deterministic Click fallback."""
    return GenericLLMTestStrategy(fallback_strategy=ClickCuratedTestStrategy())


def register_default_test_strategies(
    registry: StrategyRegistry,
    *,
    include_click_curated: bool = True,
) -> StrategyRegistry:
    """Register test-only strategies cleanly without touching patch modules."""
    fallback = ClickCuratedTestStrategy() if include_click_curated else None
    registry.register_test_strategy(GenericLLMTestStrategy(fallback_strategy=fallback))
    return registry
