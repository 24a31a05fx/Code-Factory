"""LLM-backed reusable PatchStrategy with strict validation and honest fallback."""

from __future__ import annotations

from pathlib import Path

from code_factory.adapters.base import read_git_blob
from code_factory.ideation.llm_client import (
    GenerationProvenance,
    LLMClient,
    LLMMessage,
    StructuredPatchPayload,
)
from code_factory.strategies.base import PatchStrategy, StrategyNotFoundError
from code_factory.strategies.patch_validator import (
    build_unified_diff_for_updates,
    validate_patch_candidate,
)
from code_factory.synthesis.models import ReferencePatch, TaskSpecification


def _build_patch_messages(
    spec: TaskSpecification, originals: dict[str, str]
) -> list[LLMMessage]:
    files_blob = "\n\n".join(
        f"=== FILE: {rel_path} ===\n{content}"
        for rel_path, content in originals.items()
    )
    return [
        LLMMessage(
            role="system",
            content=(
                "Return strict JSON matching StructuredPatchPayload: "
                "{modified_files: [...], file_updates: [{path, updated_source}], summary}. "
                "Modify only relevant_modules, never touch tests/, and obey all constraints."
            ),
        ),
        LLMMessage(
            role="user",
            content=(
                f"{spec.instruction_markdown}\n\n"
                f"Target Base Commit: {spec.base_commit}\n"
                f"Allowed Modules: {spec.relevant_modules}\n\n{files_blob}"
            ),
        ),
    ]


def _render_diff_from_payload(
    payload: StructuredPatchPayload,
    originals: dict[str, str],
) -> str:
    if payload.file_updates:
        updated: dict[str, str] = {}
        for item in payload.file_updates:
            if item.path not in originals:
                raise ValueError(
                    f"LLM update references unauthorized file {item.path!r}."
                )
            updated[item.path] = item.updated_source
        return build_unified_diff_for_updates(
            originals, updated, ordered_files=[u.path for u in payload.file_updates]
        )
    diff_text = payload.unified_diff.replace("\r\n", "\n")
    return diff_text if diff_text.endswith("\n") else diff_text + "\n"


def _synthesize_via_llm(
    spec: TaskSpecification,
    repo_dir: Path,
    llm_client: LLMClient,
    strategy_id: str,
) -> ReferencePatch:
    originals = {
        rel_path: read_git_blob(repo_dir, spec.base_commit, rel_path)
        for rel_path in spec.relevant_modules
    }
    raw_text, call_prov = llm_client.generate_text(
        "patch_generator", _build_patch_messages(spec, originals)
    )
    payload = StructuredPatchPayload.parse_json_response(raw_text)
    patch_text = _render_diff_from_payload(payload, originals)
    valid, errors = validate_patch_candidate(
        repo_dir=repo_dir,
        base_commit=spec.base_commit,
        allowed_modules=spec.relevant_modules,
        patch_text=patch_text,
        declared_modified_files=payload.modified_files,
    )
    if not valid:
        raise ValueError("LLM patch failed validation: " + "; ".join(errors))

    prov = GenerationProvenance(
        stage="patch",
        strategy_id=strategy_id,
        mode="llm",
        provider=call_prov.provider,
        model=call_prov.model,
        prompt_chars=call_prov.prompt_chars,
        response_chars=call_prov.response_chars,
    )
    return ReferencePatch(
        slug=spec.slug,
        base_commit=spec.base_commit,
        modified_files=list(payload.modified_files),
        patch_text=patch_text,
        apply_check_passed=True,
        generator_mode=f"llm:{call_prov.provider}:{call_prov.model}",
        provenance=prov,
    )


class GenericLLMPatchStrategy:
    """Consumes and validates LLM StructuredPatchPayload responses for any TaskSpecification."""

    strategy_id = "generic_llm_patch"

    def __init__(self, fallback_strategy: PatchStrategy | None = None) -> None:
        self._fallback = fallback_strategy

    def supports_patch(self, spec: TaskSpecification) -> bool:
        return bool(spec.relevant_modules)

    def _run_fallback(
        self, spec: TaskSpecification, repo_dir: Path, reason: str | None
    ) -> ReferencePatch:
        if self._fallback is None or not self._fallback.supports_patch(spec):
            if reason:
                raise ValueError(reason)
            raise StrategyNotFoundError(
                f"No offline deterministic PatchStrategy supports {spec.slug!r}."
            )
        patch = self._fallback.synthesize_patch(spec, repo_dir, llm_client=None)
        if reason is None:
            return patch
        prev_prov = patch.provenance
        prov = GenerationProvenance(
            stage="patch",
            strategy_id=prev_prov.strategy_id if prev_prov else self._fallback.strategy_id,
            mode="deterministic_fallback",
            fallback_reason=reason,
        )
        return patch.model_copy(
            update={
                "generator_mode": f"deterministic_fallback:{prov.strategy_id}",
                "provenance": prov,
            }
        )

    def synthesize_patch(
        self,
        spec: TaskSpecification,
        repo_dir: Path,
        *,
        llm_client: LLMClient | None = None,
        allow_fallback: bool = True,
    ) -> ReferencePatch:
        if llm_client is None or not llm_client.is_configured():
            return self._run_fallback(spec, repo_dir, reason=None)

        try:
            return _synthesize_via_llm(spec, repo_dir, llm_client, self.strategy_id)
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}"
            if (
                not allow_fallback
                or self._fallback is None
                or not self._fallback.supports_patch(spec)
            ):
                raise RuntimeError(f"Patch synthesis failed for {spec.slug!r}: {reason}") from exc
            return self._run_fallback(spec, repo_dir, reason=reason)
