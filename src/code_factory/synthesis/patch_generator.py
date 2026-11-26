"""Stage B1 reference patch facade consuming structured LLM or deterministic strategies."""

from __future__ import annotations

from pathlib import Path

from code_factory.adapters.base import read_git_blob
from code_factory.ideation.llm_client import LLMClient
from code_factory.strategies.base import StrategyRegistry
from code_factory.strategies.click_patches import (
    ClickCuratedPatchStrategy,
    CuratedPatchError,
)
from code_factory.strategies.generic_patches import GenericLLMPatchStrategy
from code_factory.synthesis.models import ReferencePatch, TaskSpecification


class PatchGenerationError(RuntimeError):
    """Raised when patch synthesis, git-apply check, or validation fails."""


def _default_patch_registry() -> StrategyRegistry:
    registry = StrategyRegistry()
    registry.register_patch_strategy(
        GenericLLMPatchStrategy(fallback_strategy=ClickCuratedPatchStrategy())
    )
    return registry


def generate_reference_patch(
    spec: TaskSpecification,
    repo_dir: Path,
    llm_client: LLMClient | None = None,
    *,
    registry: StrategyRegistry | None = None,
    allow_fallback: bool = True,
) -> ReferencePatch:
    """Synthesize and validate a clean ReferencePatch against spec.base_commit."""
    # Verify base_commit readability upfront so invalid commits raise PatchGenerationError.
    try:
        for rel_path in spec.relevant_modules:
            read_git_blob(repo_dir, spec.base_commit, rel_path)
        active_registry = registry or _default_patch_registry()
        strategy = active_registry.resolve_patch_strategy(spec)
        return strategy.synthesize_patch(
            spec,
            repo_dir,
            llm_client=llm_client,
            allow_fallback=allow_fallback,
        )
    except CuratedPatchError as exc:
        raise PatchGenerationError(str(exc)) from exc
    except RuntimeError as exc:
        raise PatchGenerationError(str(exc)) from exc
