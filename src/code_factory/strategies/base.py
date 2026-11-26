"""Layer C extensible strategy interfaces and capability-based registry."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from code_factory.analyzer.models import RepoProfile
from code_factory.ideation.llm_client import LLMClient
from code_factory.ideation.models import FeatureCandidate
from code_factory.synthesis.models import (
    FeatureTestBundle,
    ReferencePatch,
    TaskSpecification,
)


class StrategyNotFoundError(LookupError):
    """Raised when no registered strategy can synthesize an artifact for a candidate."""


class ArtifactValidationError(RuntimeError):
    """Raised when a synthesized specification, patch, or test fails validation."""


class SpecStrategy(Protocol):
    """Strategy interface for turning a FeatureCandidate into a TaskSpecification."""

    strategy_id: str

    def supports_spec(self, candidate: FeatureCandidate, profile: RepoProfile) -> bool:
        """Return True if this strategy can create a spec for candidate."""
        ...

    def synthesize_specification(
        self,
        candidate: FeatureCandidate,
        profile: RepoProfile,
        *,
        llm_client: LLMClient | None = None,
        allow_fallback: bool = True,
    ) -> TaskSpecification:
        """Generate a validated TaskSpecification without touching patch details."""
        ...


class PatchStrategy(Protocol):
    """Strategy interface for creating validated ReferencePatch artifacts."""

    strategy_id: str

    def supports_patch(self, spec: TaskSpecification) -> bool:
        """Return True if this strategy can synthesize a patch for spec."""
        ...

    def synthesize_patch(
        self,
        spec: TaskSpecification,
        repo_dir: Path,
        *,
        llm_client: LLMClient | None = None,
        allow_fallback: bool = True,
    ) -> ReferencePatch:
        """Generate and validate a clean unified git diff implementing spec."""
        ...


class TestStrategy(Protocol):
    """Strategy interface for creating decoupled black-box feature tests."""

    strategy_id: str

    def supports_tests(self, spec: TaskSpecification, profile: RepoProfile) -> bool:
        """Return True if this strategy can synthesize tests for spec."""
        ...

    def synthesize_tests(
        self,
        spec: TaskSpecification,
        profile: RepoProfile,
        *,
        mandatory_regression_files: Sequence[str] = (),
        llm_client: LLMClient | None = None,
        allow_fallback: bool = True,
    ) -> FeatureTestBundle:
        """Generate validated black-box tests solely from spec and RepoProfile."""
        ...


class FeatureStrategy(Protocol):
    """Unified strategy handling spec, patch, and independent tests for a feature class."""

    strategy_id: str

    def supports(self, candidate: FeatureCandidate, profile: RepoProfile) -> bool:
        """Return True if this unified strategy supports candidate."""
        ...

    def build_specification(
        self,
        candidate: FeatureCandidate,
        profile: RepoProfile,
        *,
        llm_client: LLMClient | None = None,
    ) -> TaskSpecification:
        ...

    def build_patch(
        self,
        spec: TaskSpecification,
        repo_dir: Path,
        *,
        llm_client: LLMClient | None = None,
    ) -> ReferencePatch:
        ...

    def build_tests(
        self,
        spec: TaskSpecification,
        profile: RepoProfile,
        *,
        mandatory_regression_files: Sequence[str] = (),
        llm_client: LLMClient | None = None,
    ) -> FeatureTestBundle:
        ...


class _UnifiedFeatureAdapter:
    """Adapt a FeatureStrategy cleanly into independent Spec, Patch, and Test protocols."""

    def __init__(self, feature_strategy: FeatureStrategy) -> None:
        self._inner = feature_strategy
        self.strategy_id = feature_strategy.strategy_id
        self._supported_slugs: set[str] = set()

    def supports_spec(self, candidate: FeatureCandidate, profile: RepoProfile) -> bool:
        ok = self._inner.supports(candidate, profile)
        if ok:
            self._supported_slugs.add(candidate.slug)
        return ok

    def supports_patch(self, spec: TaskSpecification) -> bool:
        return spec.slug in self._supported_slugs

    def supports_tests(self, spec: TaskSpecification, profile: RepoProfile) -> bool:
        del profile
        return spec.slug in self._supported_slugs

    def synthesize_specification(
        self,
        candidate: FeatureCandidate,
        profile: RepoProfile,
        *,
        llm_client: LLMClient | None = None,
        allow_fallback: bool = True,
    ) -> TaskSpecification:
        del allow_fallback
        return self._inner.build_specification(candidate, profile, llm_client=llm_client)

    def synthesize_patch(
        self,
        spec: TaskSpecification,
        repo_dir: Path,
        *,
        llm_client: LLMClient | None = None,
        allow_fallback: bool = True,
    ) -> ReferencePatch:
        del allow_fallback
        return self._inner.build_patch(spec, repo_dir, llm_client=llm_client)

    def synthesize_tests(
        self,
        spec: TaskSpecification,
        profile: RepoProfile,
        *,
        mandatory_regression_files: Sequence[str] = (),
        llm_client: LLMClient | None = None,
        allow_fallback: bool = True,
    ) -> FeatureTestBundle:
        del allow_fallback
        return self._inner.build_tests(
            spec,
            profile,
            mandatory_regression_files=mandatory_regression_files,
            llm_client=llm_client,
        )


class StrategyRegistry:
    """Extensible strategy registry resolving strategies without slug conditionals."""

    def __init__(self) -> None:
        self._spec_strategies: list[SpecStrategy] = []
        self._patch_strategies: list[PatchStrategy] = []
        self._test_strategies: list[TestStrategy] = []

    def register_spec_strategy(
        self, strategy: SpecStrategy, *, prepend: bool = False
    ) -> None:
        """Register a SpecStrategy at the front or back of resolution order."""
        if prepend:
            self._spec_strategies.insert(0, strategy)
        else:
            self._spec_strategies.append(strategy)

    def register_patch_strategy(
        self, strategy: PatchStrategy, *, prepend: bool = False
    ) -> None:
        """Register a PatchStrategy at the front or back of resolution order."""
        if prepend:
            self._patch_strategies.insert(0, strategy)
        else:
            self._patch_strategies.append(strategy)

    def register_test_strategy(
        self, strategy: TestStrategy, *, prepend: bool = False
    ) -> None:
        """Register a TestStrategy at the front or back of resolution order."""
        if prepend:
            self._test_strategies.insert(0, strategy)
        else:
            self._test_strategies.append(strategy)

    def register_feature_strategy(
        self, strategy: FeatureStrategy, *, prepend: bool = False
    ) -> None:
        """Register a unified FeatureStrategy across spec, patch, and test stages."""
        adapter = _UnifiedFeatureAdapter(strategy)
        self.register_spec_strategy(adapter, prepend=prepend)
        self.register_patch_strategy(adapter, prepend=prepend)
        self.register_test_strategy(adapter, prepend=prepend)

    def resolve_spec_strategy(
        self, candidate: FeatureCandidate, profile: RepoProfile
    ) -> SpecStrategy:
        """Return first registered SpecStrategy supporting candidate."""
        for strategy in self._spec_strategies:
            if strategy.supports_spec(candidate, profile):
                return strategy
        raise StrategyNotFoundError(
            f"No SpecStrategy registered for candidate {candidate.slug!r} "
            f"(archetype={candidate.archetype!r})."
        )

    def resolve_patch_strategy(self, spec: TaskSpecification) -> PatchStrategy:
        """Return first registered PatchStrategy supporting spec."""
        for strategy in self._patch_strategies:
            if strategy.supports_patch(spec):
                return strategy
        raise StrategyNotFoundError(
            f"No PatchStrategy registered for task {spec.slug!r} "
            f"(archetype={spec.archetype!r})."
        )

    def resolve_test_strategy(
        self, spec: TaskSpecification, profile: RepoProfile
    ) -> TestStrategy:
        """Return first registered TestStrategy supporting spec."""
        for strategy in self._test_strategies:
            if strategy.supports_tests(spec, profile):
                return strategy
        raise StrategyNotFoundError(
            f"No TestStrategy registered for task {spec.slug!r} "
            f"(archetype={spec.archetype!r})."
        )
