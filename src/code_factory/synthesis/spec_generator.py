"""Stage A specification facade delegating cleanly through SpecStrategy registry."""

from __future__ import annotations

from code_factory.analyzer.models import RepoProfile
from code_factory.ideation.llm_client import LLMClient
from code_factory.ideation.models import FeatureCandidate
from code_factory.strategies.base import StrategyRegistry
from code_factory.strategies.click_specs import ClickCuratedSpecStrategy
from code_factory.strategies.generic_specs import GenericPythonSpecStrategy
from code_factory.synthesis.models import TaskSpecification


def _default_spec_registry() -> StrategyRegistry:
    registry = StrategyRegistry()
    registry.register_spec_strategy(ClickCuratedSpecStrategy())
    registry.register_spec_strategy(GenericPythonSpecStrategy())
    return registry


def generate_task_specification(
    candidate: FeatureCandidate,
    profile: RepoProfile,
    llm_client: LLMClient | None = None,
    *,
    registry: StrategyRegistry | None = None,
    allow_fallback: bool = True,
) -> TaskSpecification:
    """Create a structured TaskSpecification and instruction.md via registered SpecStrategy."""
    active_registry = registry or _default_spec_registry()
    strategy = active_registry.resolve_spec_strategy(candidate, profile)
    return strategy.synthesize_specification(
        candidate,
        profile,
        llm_client=llm_client,
        allow_fallback=allow_fallback,
    )
