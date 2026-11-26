"""Provider-agnostic structured LLM client abstraction with provenance logging."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator


class LLMConfigurationError(RuntimeError):
    """Raised when an external LLM provider is requested without valid credentials."""


class LLMConfig(BaseModel):
    """Runtime configuration for optional external LLM integration."""

    model_config = ConfigDict(frozen=True)

    provider: Literal["disabled", "litellm", "openai_compatible"] = "disabled"
    model: str = ""
    api_key_env: str = ""
    base_url: str | None = None
    temperature: float = 0.2
    max_tokens: int = 4096


class LLMMessage(BaseModel):
    """Single prompt message exchanged with a language model."""

    model_config = ConfigDict(frozen=True)

    role: Literal["system", "user", "assistant"]
    content: str


class LLMProvenanceRecord(BaseModel):
    """Reproducible log entry for one raw LLM completion call."""

    model_config = ConfigDict(frozen=True)

    stage: str
    provider: str
    model: str
    prompt_chars: int
    response_chars: int
    used_external_llm: bool


class GenerationProvenance(BaseModel):
    """Audit record documenting which strategy and mode produced an artifact."""

    model_config = ConfigDict(frozen=True)

    stage: Literal["discovery", "spec", "patch", "tests"]
    strategy_id: str
    mode: Literal["deterministic", "llm", "deterministic_fallback"]
    provider: str | None = None
    model: str | None = None
    fallback_reason: str | None = None
    prompt_chars: int = 0
    response_chars: int = 0


def _strip_json_fences(raw_text: str) -> str:
    cleaned = raw_text.strip()
    if not cleaned.startswith("```"):
        return cleaned
    lines = cleaned.splitlines()
    if len(lines) >= 3 and lines[-1].strip().startswith("```"):
        return "\n".join(lines[1:-1]).strip()
    return cleaned


class LLMClient(Protocol):
    """Protocol implemented by external LLM adapters and offline test doubles."""

    def is_configured(self) -> bool:
        """Return True when external inference credentials are available."""
        ...

    def generate_text(
        self,
        stage: str,
        messages: list[LLMMessage],
    ) -> tuple[str, LLMProvenanceRecord]:
        """Generate text from structured messages and return response + provenance."""
        ...


@dataclass
class DisabledLLMClient:
    """Default offline client when no external LLM provider is configured."""

    reason: str = (
        "External LLM provider intentionally unconfigured; using deterministic backend."
    )

    def is_configured(self) -> bool:
        return False

    def generate_text(
        self,
        stage: str,
        messages: list[LLMMessage],
    ) -> tuple[str, LLMProvenanceRecord]:
        raise LLMConfigurationError(
            f"External LLM call requested at stage {stage!r} while provider is disabled: "
            f"{self.reason}"
        )


class LiteLLMClient:
    """Configurable LiteLLM-backed client reading credentials lazily from environment."""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config

    def is_configured(self) -> bool:
        if self.config.provider == "disabled" or not self.config.model:
            return False
        if self.config.api_key_env:
            return bool(os.environ.get(self.config.api_key_env))
        return self.config.base_url is not None

    def generate_text(
        self,
        stage: str,
        messages: list[LLMMessage],
    ) -> tuple[str, LLMProvenanceRecord]:
        if not self.is_configured():
            raise LLMConfigurationError(
                f"LLM provider {self.config.provider!r} is missing model or API key env "
                f"{self.config.api_key_env!r} for stage {stage!r}."
            )

        import litellm

        payload = [{"role": m.role, "content": m.content} for m in messages]
        kwargs: dict[str, Any] = {
            "model": self.config.model,
            "messages": payload,
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }
        if self.config.api_key_env:
            kwargs["api_key"] = os.environ[self.config.api_key_env]
        if self.config.base_url:
            kwargs["api_base"] = self.config.base_url

        response = litellm.completion(**kwargs)
        content = str(response.choices[0].message.content or "")
        prompt_chars = sum(len(m.content) for m in messages)
        provenance = LLMProvenanceRecord(
            stage=stage,
            provider=self.config.provider,
            model=self.config.model,
            prompt_chars=prompt_chars,
            response_chars=len(content),
            used_external_llm=True,
        )
        return content, provenance


def create_llm_client(config: LLMConfig | None = None) -> LLMClient:
    """Instantiate an LLM client matching config without hard-coding a vendor."""
    if config is None or config.provider == "disabled":
        return DisabledLLMClient()
    return LiteLLMClient(config)


class StructuredSpecPayload(BaseModel):
    """Validated JSON contract for LLM specification generation/refinement."""

    model_config = ConfigDict(frozen=True)

    problem_statement: str
    objective: str
    requirements: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)

    @field_validator("problem_statement", "objective")
    @classmethod
    def _non_empty_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Specification text field must be non-empty.")
        return cleaned

    @classmethod
    def parse_json_response(cls, raw_text: str) -> StructuredSpecPayload:
        data = json.loads(_strip_json_fences(raw_text))
        return cls.model_validate(data)


class StructuredFileReplacement(BaseModel):
    """Single modified source file returned by structured LLM patch synthesis."""

    model_config = ConfigDict(frozen=True)

    path: str
    updated_source: str

    @field_validator("path")
    @classmethod
    def _safe_rel_path(cls, value: str) -> str:
        cleaned = value.strip().replace("\\", "/")
        if not cleaned or cleaned.startswith("/") or ".." in Path(cleaned).parts:
            raise ValueError(f"Unsafe patch target path {value!r}.")
        return cleaned


class StructuredPatchPayload(BaseModel):
    """Validated JSON contract for LLM reference patch generation."""

    model_config = ConfigDict(frozen=True)

    modified_files: list[str] = Field(default_factory=list)
    file_updates: list[StructuredFileReplacement] = Field(default_factory=list)
    unified_diff: str = ""
    summary: str = ""

    @field_validator("modified_files")
    @classmethod
    def _check_modified_files(cls, files: list[str]) -> list[str]:
        cleaned: list[str] = []
        for entry in files:
            norm = entry.strip().replace("\\", "/")
            if not norm or norm.startswith("/") or ".." in Path(norm).parts:
                raise ValueError(f"Unsafe modified_files entry {entry!r}.")
            cleaned.append(norm)
        if not cleaned:
            raise ValueError("StructuredPatchPayload requires non-empty modified_files.")
        return cleaned

    @classmethod
    def parse_json_response(cls, raw_text: str) -> StructuredPatchPayload:
        data = json.loads(_strip_json_fences(raw_text))
        payload = cls.model_validate(data)
        if not payload.file_updates and not payload.unified_diff.strip():
            raise ValueError(
                "StructuredPatchPayload must provide file_updates or unified_diff."
            )
        return payload


class StructuredTestPayload(BaseModel):
    """Validated JSON contract for LLM independent feature test generation."""

    model_config = ConfigDict(frozen=True)

    test_filename: str
    test_source: str
    relevant_pass_to_pass_files: list[str] = Field(default_factory=list)

    @field_validator("test_filename")
    @classmethod
    def _check_filename(cls, value: str) -> str:
        cleaned = value.strip().replace("\\", "/")
        if (
            not cleaned.endswith(".py")
            or "/" in cleaned
            or ".." in cleaned
            or not cleaned.startswith("test_")
        ):
            raise ValueError(
                f"test_filename must be a basename like 'test_*.py', got {value!r}."
            )
        return cleaned

    @field_validator("test_source")
    @classmethod
    def _non_empty_source(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("test_source must be non-empty.")
        return value

    @classmethod
    def parse_json_response(cls, raw_text: str) -> StructuredTestPayload:
        data = json.loads(_strip_json_fences(raw_text))
        return cls.model_validate(data)
