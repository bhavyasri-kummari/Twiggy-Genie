"""Official Google Gemini REST API provider (`gemini-3.8-flash`).

Uses `httpx.AsyncClient` directly against the official Gemini `v1beta`
`generateContent` REST endpoint — zero extra vendor SDK dependencies.

Security properties:
- Authenticates via the `x-goog-api-key` HTTP header (NEVER query string `?key=`).
- Redacts `api_key` from `__repr__()` and scrubs it from every error message.
- Validates `model` strictly against `^[A-Za-z0-9._-]+$` to prevent path injection.
- Never executes arbitrary code, never accesses the DB, and never grants
  authorization or confirmation approval — all tool calls flow back to
  `AgentOrchestrator` and its deterministic gates.
- Skips `thought: true` model parts so internal reasoning text is never emitted
  as user-facing assistant replies.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import weakref
from collections.abc import Sequence
from typing import Any

import httpx

from agent.providers.base import (
    LLMMessage,
    LLMProviderError,
    LLMProviderNotConfiguredError,
    LLMResponse,
    StopReason,
    ToolCall,
    ToolDefinition,
)
from agent.safety import scrub_secrets

DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_MAX_ERROR_MESSAGE_LEN = 300
_MAX_PER_ATTEMPT_TIMEOUT_SECONDS = 20.0
_MAX_TIMEOUT_RETRIES = 1

logger = logging.getLogger(__name__)


def _to_response_object(raw_content: str) -> dict[str, Any]:
    """Ensure Gemini `functionResponse.response` is always a JSON object."""
    if not raw_content:
        return {"result": ""}
    try:
        parsed = json.loads(raw_content)
    except Exception:
        return {"result": raw_content}
    if isinstance(parsed, dict):
        return parsed
    return {"result": parsed}


def _build_gemini_contents(messages: Sequence[LLMMessage]) -> list[dict[str, Any]]:
    contents: list[dict[str, Any]] = []
    for msg in messages:
        if msg.role == "user":
            contents.append(
                {
                    "role": "user",
                    "parts": [{"text": msg.content}],
                }
            )
        elif msg.role == "assistant":
            parts: list[dict[str, Any]] = []
            if msg.content:
                parts.append({"text": msg.content})
            for tc in msg.tool_calls:
                fc: dict[str, Any] = {
                    "name": tc.name,
                    "args": tc.arguments if isinstance(tc.arguments, dict) else {},
                }
                part: dict[str, Any] = {"functionCall": fc}
                if isinstance(tc.thought_signature, str) and tc.thought_signature:
                    part["thoughtSignature"] = tc.thought_signature
                parts.append(part)
            if not parts:
                parts.append({"text": ""})
            contents.append({"role": "model", "parts": parts})
        elif msg.role == "tool":
            contents.append(
                {
                    "role": "function",
                    "parts": [
                        {
                            "functionResponse": {
                                "name": msg.tool_name or "unknown_tool",
                                "response": _to_response_object(msg.content),
                            }
                        }
                    ],
                }
            )
    return contents


def _build_gemini_tools(tools: Sequence[ToolDefinition]) -> list[dict[str, Any]]:
    if not tools:
        return []
    declarations: list[dict[str, Any]] = []
    for tool in tools:
        schema = tool.input_schema if isinstance(tool.input_schema, dict) else {"type": "object"}
        declarations.append(
            {
                "name": tool.name,
                "description": tool.description,
                "parametersJsonSchema": schema,
            }
        )
    return [{"functionDeclarations": declarations}]


def _extract_usage(data: dict[str, Any]) -> dict[str, int] | None:
    meta = data.get("usageMetadata")
    if not isinstance(meta, dict):
        return None
    usage: dict[str, int] = {}
    mapping = (
        ("promptTokenCount", "prompt_tokens"),
        ("candidatesTokenCount", "completion_tokens"),
        ("totalTokenCount", "total_tokens"),
    )
    for src, dst in mapping:
        val = meta.get(src)
        if isinstance(val, int) and not isinstance(val, bool):
            usage[dst] = val
    return usage or None


class GeminiLLMProvider:
    """Google Gemini `generateContent` REST provider implementing `LLMProvider`."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = DEFAULT_GEMINI_MODEL,
        base_url: str = DEFAULT_GEMINI_BASE_URL,
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        cleaned_key = (api_key or "").strip()
        if not cleaned_key:
            raise LLMProviderNotConfiguredError(
                "GEMINI_API_KEY must be set to use the Gemini provider."
            )
        cleaned_model = (model or DEFAULT_GEMINI_MODEL).strip()
        if not _MODEL_NAME_RE.match(cleaned_model):
            raise LLMProviderNotConfiguredError(
                f"Invalid Gemini model identifier: {cleaned_model!r}."
            )
        cleaned_base = (base_url or DEFAULT_GEMINI_BASE_URL).strip().rstrip("/")
        if not cleaned_base.startswith(("https://", "http://")):
            raise LLMProviderNotConfiguredError("Invalid Gemini API base URL.")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive.")

        self._api_key = cleaned_key
        self._model = cleaned_model
        self._base_url = cleaned_base
        self._timeout_seconds = timeout_seconds
        self._transport = transport
        self._call_counter = 0
        # Loop-bound keep-alive clients avoid repeated DNS/TCP/TLS handshakes
        # during multi-step tool turns without leaking closed loops across tests.
        self._clients: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = (
            weakref.WeakKeyDictionary()
        )

    def _build_timeout(self) -> httpx.Timeout:
        per_attempt = min(self._timeout_seconds, _MAX_PER_ATTEMPT_TIMEOUT_SECONDS)
        conn_timeout = min(10.0, per_attempt)
        return httpx.Timeout(
            connect=conn_timeout,
            read=per_attempt,
            write=conn_timeout,
            pool=conn_timeout,
        )

    def _get_client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        client = self._clients.get(loop)
        if client is None or client.is_closed:
            client = httpx.AsyncClient(
                transport=self._transport,
                timeout=self._build_timeout(),
            )
            self._clients[loop] = client
        return client

    async def _reset_client(self) -> None:
        loop = asyncio.get_running_loop()
        stale = self._clients.pop(loop, None)
        if stale is not None and not stale.is_closed:
            try:
                await stale.aclose()
            except Exception:
                pass

    def __repr__(self) -> str:
        return f"GeminiLLMProvider(model={self._model!r}, api_key=[REDACTED])"

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def model_name(self) -> str:
        return self._model

    def _next_call_id(self) -> str:
        self._call_counter += 1
        return f"gemini_call_{self._call_counter}"

    def _scrub(self, text: str) -> str:
        return scrub_secrets(text, (self._api_key,))

    def _extract_error_message(self, response: httpx.Response) -> str:
        """Safely extract, scrub, and bound `error.message` from a JSON error response."""
        try:
            payload = response.json()
        except Exception:
            return ""
        if not isinstance(payload, dict):
            return ""
        error_obj = payload.get("error")
        if not isinstance(error_obj, dict):
            return ""
        raw_message = error_obj.get("message")
        if not isinstance(raw_message, str):
            return ""
        normalized = " ".join(raw_message.split())
        if not normalized:
            return ""
        scrubbed = self._scrub(normalized)
        if len(scrubbed) > _MAX_ERROR_MESSAGE_LEN:
            return f"{scrubbed[: _MAX_ERROR_MESSAGE_LEN - 3]}..."
        return scrubbed

    def _endpoint_url(self) -> str:
        # API key is passed exclusively via the x-goog-api-key header, never in the URL.
        return f"{self._base_url}/models/{self._model}:generateContent"

    def _parse_response(self, data: Any) -> LLMResponse:
        if not isinstance(data, dict):
            raise LLMProviderError("Gemini API returned a non-object JSON payload.")

        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            prompt_feedback = data.get("promptFeedback")
            if isinstance(prompt_feedback, dict) and prompt_feedback.get("blockReason"):
                return LLMResponse(
                    content="I cannot fulfill that request because it was blocked by safety filters.",
                    tool_calls=(),
                    stop_reason="error",
                    provider=self.provider_name,
                    model=self._model,
                    usage=_extract_usage(data),
                )
            raise LLMProviderError("Gemini API response did not contain any candidates.")

        first = candidates[0]
        if not isinstance(first, dict):
            raise LLMProviderError("Gemini API candidate entry is malformed.")

        content_obj = first.get("content")
        parts: list[Any] = []
        if content_obj is not None:
            if not isinstance(content_obj, dict):
                raise LLMProviderError("Gemini API candidate content is malformed.")
            raw_parts = content_obj.get("parts")
            if raw_parts is not None:
                if not isinstance(raw_parts, list):
                    raise LLMProviderError("Gemini API candidate parts is malformed.")
                parts = raw_parts

        text_chunks: list[str] = []
        tool_calls: list[ToolCall] = []

        for part in parts:
            if not isinstance(part, dict):
                raise LLMProviderError("Gemini API response part is malformed.")
            if part.get("thought") is True:
                continue
            if "functionCall" in part:
                fc = part["functionCall"]
                if not isinstance(fc, dict):
                    raise LLMProviderError("Gemini API functionCall entry is malformed.")
                name = fc.get("name")
                if not isinstance(name, str) or not name.strip():
                    raise LLMProviderError("Gemini API functionCall is missing a valid tool name.")
                args = fc.get("args", {})
                if args is None:
                    args = {}
                if not isinstance(args, dict):
                    raise LLMProviderError(
                        f"Gemini API functionCall arguments for {name!r} must be an object."
                    )
                raw_id = fc.get("id")
                call_id = raw_id.strip() if isinstance(raw_id, str) and raw_id.strip() else self._next_call_id()
                raw_sig = part.get("thoughtSignature")
                thought_signature = raw_sig if isinstance(raw_sig, str) and raw_sig else None
                tool_calls.append(
                    ToolCall(
                        id=call_id,
                        name=name.strip(),
                        arguments=dict(args),
                        thought_signature=thought_signature,
                    )
                )
            elif "text" in part:
                raw_text = part["text"]
                if not isinstance(raw_text, str):
                    raise LLMProviderError("Gemini API text part is malformed.")
                text_chunks.append(raw_text)

        finish_reason = str(first.get("finishReason") or "STOP").upper()
        if tool_calls:
            stop_reason: StopReason = "tool_calls"
        elif finish_reason == "MAX_TOKENS":
            stop_reason = "length"
        elif finish_reason in {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT"}:
            stop_reason = "error"
        else:
            stop_reason = "stop"

        reply_text = self._scrub("".join(text_chunks).strip())
        if not reply_text and not tool_calls and stop_reason == "error":
            reply_text = "I cannot fulfill that request because the response was blocked."

        return LLMResponse(
            content=reply_text,
            tool_calls=tuple(tool_calls),
            stop_reason=stop_reason,
            provider=self.provider_name,
            model=self._model,
            usage=_extract_usage(data),
        )

    async def generate(
        self,
        *,
        system_instruction: str,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolDefinition],
        temperature: float = 0.0,
    ) -> LLMResponse:
        contents = _build_gemini_contents(messages)
        if not contents:
            raise LLMProviderError("Gemini API request requires at least one message.")

        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"temperature": float(temperature)},
        }
        if system_instruction and system_instruction.strip():
            payload["system_instruction"] = {"parts": [{"text": system_instruction}]}
        gemini_tools = _build_gemini_tools(tools)
        if gemini_tools:
            payload["tools"] = gemini_tools

        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key,
        }

        response: httpx.Response | None = None
        per_attempt = min(self._timeout_seconds, _MAX_PER_ATTEMPT_TIMEOUT_SECONDS)
        for attempt in range(_MAX_TIMEOUT_RETRIES + 1):
            try:
                client = self._get_client()
                response = await client.post(
                    self._endpoint_url(),
                    headers=headers,
                    json=payload,
                )
                break
            except httpx.TimeoutException as exc:
                await self._reset_client()
                if attempt < _MAX_TIMEOUT_RETRIES:
                    logger.warning(
                        "Gemini API attempt %d timed out after %.1fs; retrying once on a fresh connection (model=%s).",
                        attempt + 1,
                        per_attempt,
                        self._model,
                    )
                    continue
                raise LLMProviderError("Gemini API request timed out.") from exc
            except httpx.RequestError as exc:
                await self._reset_client()
                raise LLMProviderError(
                    f"Gemini API network error ({type(exc).__name__})."
                ) from exc

        if response is None:
            raise LLMProviderError("Gemini API request timed out.")

        status = response.status_code
        if status in (401, 403):
            raise LLMProviderError("Gemini API authentication failed.")
        if status == 429:
            raise LLMProviderError("Gemini API rate limit exceeded.")
        if status >= 500:
            detail = self._extract_error_message(response)
            if detail:
                raise LLMProviderError(f"Gemini API server error (HTTP {status}): {detail}")
            raise LLMProviderError(f"Gemini API server error (HTTP {status}).")
        if status >= 400:
            detail = self._extract_error_message(response)
            if detail:
                raise LLMProviderError(f"Gemini API request rejected (HTTP {status}): {detail}")
            raise LLMProviderError(f"Gemini API request rejected (HTTP {status}).")

        try:
            data = response.json()
        except Exception as exc:
            raise LLMProviderError("Gemini API returned invalid JSON.") from exc

        return self._parse_response(data)
