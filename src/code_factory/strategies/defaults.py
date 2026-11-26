"""Factory helpers assembling default StrategyRegistry instances."""

from __future__ import annotations

from code_factory.strategies.base import StrategyRegistry
from code_factory.strategies.click_patches import ClickCuratedPatchStrategy
from code_factory.strategies.click_specs import ClickCuratedSpecStrategy
from code_factory.strategies.generic_patches import GenericLLMPatchStrategy
from code_factory.strategies.generic_specs import GenericPythonSpecStrategy
from code_factory.strategies.test_defaults import register_default_test_strategies


def build_generic_strategy_registry() -> StrategyRegistry:
    """Build a purely generic LLM + structural-spec strategy registry with no Click blueprints."""
    registry = StrategyRegistry()
    registry.register_spec_strategy(GenericPythonSpecStrategy())
    registry.register_patch_strategy(GenericLLMPatchStrategy(fallback_strategy=None))
    register_default_test_strategies(registry, include_click_curated=False)
    return registry


def build_default_click_registry() -> StrategyRegistry:
    """Build full Layer C registry: generic LLM consumption + Click deterministic fallback."""
    registry = StrategyRegistry()
    registry.register_spec_strategy(ClickCuratedSpecStrategy())
    registry.register_spec_strategy(GenericPythonSpecStrategy())
    registry.register_patch_strategy(
        GenericLLMPatchStrategy(fallback_strategy=ClickCuratedPatchStrategy())
    )
    register_default_test_strategies(registry, include_click_curated=True)
    return registry
