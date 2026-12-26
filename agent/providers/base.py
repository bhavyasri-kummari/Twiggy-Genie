"""Provider-independent LLM interface and normalized dataclasses.

No vendor SDK types (Gemini, OpenAI, Anthropic, etc.) leak across this boundary.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

Role = Literal["user", "assistant", "tool"]
StopReason = Literal["stop", "tool_calls", "length", "error"]


class LLMProviderError(Exception):
    """Raised when an LLM provider fails to produce a valid completion."""


class LLMProviderNotConfiguredError(LLMProviderError):
    """Raised when the configured LLM provider is disabled, missing a key, or not yet implemented."""


@dataclass(frozen=True)
class ToolDefinition:
    """Normalized MCP tool schema passed to any LLM provider."""

    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    """Single normalized tool invocation requested by an LLM."""

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    thought_signature: str | None = None


@dataclass(frozen=True)
class LLMMessage:
    """Provider-independent conversation message."""

    role: Role
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None
    tool_name: str | None = None


@dataclass(frozen=True)
class LLMResponse:
    """Normalized completion returned by any `LLMProvider` implementation."""

    content: str
    tool_calls: tuple[ToolCall, ...] = ()
    stop_reason: StopReason = "stop"
    provider: str = "unknown"
    model: str = ""
    usage: dict[str, int] | None = None


@runtime_checkable
class LLMProvider(Protocol):
    """Protocol implemented by MockLLMProvider and future Gemini/OpenAI adapters."""

    @property
    def provider_name(self) -> str: ...

    @property
    def model_name(self) -> str: ...

    async def generate(
        self,
        *,
        system_instruction: str,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolDefinition],
        temperature: float = 0.0,
    ) -> LLMResponse: ...
