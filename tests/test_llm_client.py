"""Unit tests for provider-agnostic LLM client abstraction and provenance logging."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from code_factory.ideation.llm_client import (
    DisabledLLMClient,
    LiteLLMClient,
    LLMConfig,
    LLMConfigurationError,
    LLMMessage,
    StructuredSpecPayload,
    create_llm_client,
)


def test_disabled_client_is_default_and_raises_on_use() -> None:
    client = create_llm_client(None)
    assert isinstance(client, DisabledLLMClient)
    assert client.is_configured() is False

    disabled_cfg = create_llm_client(LLMConfig(provider="disabled", model="gpt-test"))
    assert isinstance(disabled_cfg, DisabledLLMClient)
    assert disabled_cfg.is_configured() is False

    with pytest.raises(LLMConfigurationError, match="spec_generator"):
        client.generate_text("spec_generator", [LLMMessage(role="user", content="hello")])


def test_litellm_client_checks_env_and_records_provenance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = LLMConfig(
        provider="litellm",
        model="openai/gpt-4o-mini",
        api_key_env="FACTORY_TEST_LLM_KEY",
    )
    monkeypatch.delenv("FACTORY_TEST_LLM_KEY", raising=False)

    client = LiteLLMClient(cfg)
    assert client.is_configured() is False
    with pytest.raises(LLMConfigurationError, match="FACTORY_TEST_LLM_KEY"):
        client.generate_text("spec_generator", [LLMMessage(role="user", content="hi")])

    monkeypatch.setenv("FACTORY_TEST_LLM_KEY", "test-secret")
    assert client.is_configured() is True

    captured_kwargs: dict[str, object] = {}

    def _fake_completion(**kwargs: object) -> SimpleNamespace:
        captured_kwargs.update(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))]
        )

    monkeypatch.setitem(
        sys.modules, "litellm", SimpleNamespace(completion=_fake_completion)
    )
    text, provenance = client.generate_text(
        "spec_generator",
        [LLMMessage(role="system", content="sys"), LLMMessage(role="user", content="usr")],
    )
    assert text == '{"ok": true}'
    assert captured_kwargs["model"] == "openai/gpt-4o-mini"
    assert captured_kwargs["api_key"] == "test-secret"
    assert provenance.stage == "spec_generator"
    assert provenance.used_external_llm is True
    assert provenance.prompt_chars == 6
    assert provenance.response_chars == len(text)


def test_structured_spec_payload_parses_plain_and_fenced_json() -> None:
    fenced = """```json
    {
      "problem_statement": "Missing feature",
      "objective": "Add feature cleanly",
      "requirements": ["Req 1"],
      "acceptance_criteria": ["AC 1"]
    }
    ```"""
    parsed = StructuredSpecPayload.parse_json_response(fenced)
    assert parsed.problem_statement == "Missing feature"
    assert parsed.objective == "Add feature cleanly"
    assert parsed.requirements == ["Req 1"]
    assert parsed.acceptance_criteria == ["AC 1"]
