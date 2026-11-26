"""Layer C isolated curated AST anchor patch strategy for Click 8.5.1 tasks."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from code_factory.adapters.base import read_git_blob
from code_factory.ideation.llm_client import GenerationProvenance, LLMClient
from code_factory.strategies.patch_validator import (
    build_unified_diff_for_updates,
    validate_patch_candidate,
)
from code_factory.synthesis.models import ReferencePatch, TaskSpecification


class CuratedPatchError(RuntimeError):
    """Raised when a curated Click patch anchor or validation check fails."""


@dataclass(frozen=True)
class _AnchorEdit:
    rel_path: str
    context: str
    target: str
    replacement: str


def _load_curated_edits() -> dict[str, tuple[_AnchorEdit, ...]]:
    data_path = Path(__file__).resolve().parent / "data" / "click_curated_patches.json"
    raw = json.loads(data_path.read_text(encoding="utf-8"))
    return {
        slug: tuple(_AnchorEdit(**entry) for entry in entries)
        for slug, entries in raw.items()
    }


_CLICK_CURATED_EDITS: dict[str, tuple[_AnchorEdit, ...]] = _load_curated_edits()


def _apply_anchor_edits(
    originals: dict[str, str], edits: tuple[_AnchorEdit, ...]
) -> dict[str, str]:
    updated = dict(originals)
    for edit in edits:
        current = updated[edit.rel_path]
        count = current.count(edit.target)
        if count != 1:
            raise CuratedPatchError(
                f"Expected exactly 1 occurrence of anchor {edit.context!r}, found {count}."
            )
        updated[edit.rel_path] = current.replace(edit.target, edit.replacement, 1)
    return updated


class ClickCuratedPatchStrategy:
    """Verified deterministic reference patch builders for the 5 Click shortlist tasks."""

    strategy_id = "click_curated_ast_patch"

    def supports_patch(self, spec: TaskSpecification) -> bool:
        return spec.slug in _CLICK_CURATED_EDITS

    def synthesize_patch(
        self,
        spec: TaskSpecification,
        repo_dir: Path,
        *,
        llm_client: LLMClient | None = None,
        allow_fallback: bool = True,
    ) -> ReferencePatch:
        del llm_client, allow_fallback
        if spec.slug not in _CLICK_CURATED_EDITS:
            raise KeyError(
                f"No curated Click patch builder defined for {spec.slug!r}."
            )
        originals = {
            rel_path: read_git_blob(repo_dir, spec.base_commit, rel_path)
            for rel_path in spec.relevant_modules
        }
        updated = _apply_anchor_edits(originals, _CLICK_CURATED_EDITS[spec.slug])
        patch_text = build_unified_diff_for_updates(
            originals, updated, ordered_files=spec.relevant_modules
        )
        ok, errors = validate_patch_candidate(
            repo_dir=repo_dir,
            base_commit=spec.base_commit,
            allowed_modules=spec.relevant_modules,
            patch_text=patch_text,
            declared_modified_files=spec.relevant_modules,
        )
        if not ok:
            raise CuratedPatchError("; ".join(errors))
        prov = GenerationProvenance(
            stage="patch",
            strategy_id=self.strategy_id,
            mode="deterministic",
        )
        return ReferencePatch(
            slug=spec.slug,
            base_commit=spec.base_commit,
            modified_files=list(spec.relevant_modules),
            patch_text=patch_text,
            apply_check_passed=True,
            generator_mode="deterministic_ast_diff",
            provenance=prov,
        )
