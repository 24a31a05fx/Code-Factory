"""Layer C feature-generation strategy protocols, validators, and registry."""

from code_factory.strategies.base import (
    ArtifactValidationError,
    FeatureStrategy,
    PatchStrategy,
    SpecStrategy,
    StrategyNotFoundError,
    StrategyRegistry,
    TestStrategy,
)

__all__ = [
    "ArtifactValidationError",
    "FeatureStrategy",
    "PatchStrategy",
    "SpecStrategy",
    "StrategyNotFoundError",
    "StrategyRegistry",
    "TestStrategy",
]
