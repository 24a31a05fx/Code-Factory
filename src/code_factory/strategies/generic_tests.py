"""LLM-backed reusable TestStrategy strictly isolated from patch modules."""

from __future__ import annotations

from collections.abc import Sequence

from code_factory.analyzer.models import RepoProfile
from code_factory.ideation.llm_client import (
    GenerationProvenance,
    LLMClient,
    LLMMessage,
    StructuredTestPayload,
)
from code_factory.strategies.base import StrategyNotFoundError, TestStrategy
from code_factory.strategies.test_validator import (
    select_pass_to_pass_ids,
    validate_feature_tests_candidate,
)
from code_factory.synthesis.models import FeatureTestBundle, TaskSpecification


def _build_test_messages(spec: TaskSpecification, profile: RepoProfile) -> list[LLMMessage]:
    relevant_apis = []
    for mod in profile.modules:
        if mod.relative_path in spec.relevant_modules:
            relevant_apis.append(
                f"{mod.module_name}: classes={[c.name for c in mod.classes]}, "
                f"funcs={[f.name for f in mod.functions]}"
            )
    return [
        LLMMessage(
            role="system",
            content=(
                "Write black-box pytest acceptance tests in strict JSON matching "
                "StructuredTestPayload {test_filename, test_source, relevant_pass_to_pass_files}. "
                "Test only documented public APIs and CLI behavior from instruction.md."
            ),
        ),
        LLMMessage(
            role="user",
            content=(
                f"{spec.instruction_markdown}\n\n"
                f"Existing Public Symbols Context:\n" + "\n".join(relevant_apis)
            ),
        ),
    ]


def _synthesize_tests_via_llm(
    spec: TaskSpecification,
    profile: RepoProfile,
    *,
    mandatory_regression_files: Sequence[str],
    llm_client: LLMClient,
    strategy_id: str,
) -> FeatureTestBundle:
    raw_text, call_prov = llm_client.generate_text(
        "test_generator", _build_test_messages(spec, profile)
    )
    payload = StructuredTestPayload.parse_json_response(raw_text)
    valid, f2p_ids, errors = validate_feature_tests_candidate(
        test_filename=payload.test_filename,
        test_source=payload.test_source,
        spec=spec,
    )
    if not valid:
        raise ValueError("LLM feature tests failed validation: " + "; ".join(errors))

    p2p_files = list(
        dict.fromkeys(
            [
                *spec.relevant_regression_tests,
                *payload.relevant_pass_to_pass_files,
                *mandatory_regression_files,
            ]
        )
    )
    p2p_ids = select_pass_to_pass_ids(profile, p2p_files)
    prov = GenerationProvenance(
        stage="tests",
        strategy_id=strategy_id,
        mode="llm",
        provider=call_prov.provider,
        model=call_prov.model,
        prompt_chars=call_prov.prompt_chars,
        response_chars=call_prov.response_chars,
    )
    return FeatureTestBundle(
        slug=spec.slug,
        test_filename=payload.test_filename,
        test_source=payload.test_source,
        fail_to_pass_ids=f2p_ids,
        relevant_pass_to_pass_files=p2p_files,
        pass_to_pass_ids=p2p_ids,
        generator_mode=f"llm:{call_prov.provider}:{call_prov.model}",
        provenance=prov,
    )


class GenericLLMTestStrategy:
    """Consumes and validates LLM StructuredTestPayload without reading patch artifacts."""

    strategy_id = "generic_llm_tests"

    def __init__(self, fallback_strategy: TestStrategy | None = None) -> None:
        self._fallback = fallback_strategy

    def supports_tests(self, spec: TaskSpecification, profile: RepoProfile) -> bool:
        del profile
        return bool(spec.acceptance_criteria and spec.public_api_contract)

    def _run_fallback(
        self,
        spec: TaskSpecification,
        profile: RepoProfile,
        *,
        mandatory_regression_files: Sequence[str],
        reason: str | None,
    ) -> FeatureTestBundle:
        if self._fallback is None or not self._fallback.supports_tests(spec, profile):
            if reason:
                raise ValueError(reason)
            raise StrategyNotFoundError(
                f"No offline deterministic TestStrategy supports {spec.slug!r}."
            )
        bundle = self._fallback.synthesize_tests(
            spec,
            profile,
            mandatory_regression_files=mandatory_regression_files,
            llm_client=None,
        )
        if reason is None:
            return bundle
        prev_prov = bundle.provenance
        prov = GenerationProvenance(
            stage="tests",
            strategy_id=prev_prov.strategy_id if prev_prov else self._fallback.strategy_id,
            mode="deterministic_fallback",
            fallback_reason=reason,
        )
        return bundle.model_copy(
            update={
                "generator_mode": f"deterministic_fallback:{prov.strategy_id}",
                "provenance": prov,
            }
        )

    def synthesize_tests(
        self,
        spec: TaskSpecification,
        profile: RepoProfile,
        *,
        mandatory_regression_files: Sequence[str] = (),
        llm_client: LLMClient | None = None,
        allow_fallback: bool = True,
    ) -> FeatureTestBundle:
        if llm_client is None or not llm_client.is_configured():
            return self._run_fallback(
                spec,
                profile,
                mandatory_regression_files=mandatory_regression_files,
                reason=None,
            )

        try:
            return _synthesize_tests_via_llm(
                spec,
                profile,
                mandatory_regression_files=mandatory_regression_files,
                llm_client=llm_client,
                strategy_id=self.strategy_id,
            )
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}"
            if (
                not allow_fallback
                or self._fallback is None
                or not self._fallback.supports_tests(spec, profile)
            ):
                raise RuntimeError(f"Test synthesis failed for {spec.slug!r}: {reason}") from exc
            return self._run_fallback(
                spec,
                profile,
                mandatory_regression_files=mandatory_regression_files,
                reason=reason,
            )
