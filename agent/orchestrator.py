"""Bounded, safety-gated AI agent orchestrator for Twiggy Genie (Stage 4B Part 3).

Security & lifecycle guarantees:
- Communicates with commerce APIs exclusively through `MCPToolBridge` using the
  caller's authenticated Bearer JWT (zero direct DB access).
- Enforces `LLM_MAX_TURNS` and `LLM_MAX_TOOL_CALLS` caps from `Settings`.
- Enforces strict 8-tool allowlist, argument-type validation, cart-mutation
  consent gate, and out-of-band `ConfirmationGate` before every tool call.
- Wraps every MCP tool output (and error) inside an untrusted data envelope
  before returning it to the LLM.
- Preserves client-held one-time `confirmation_id` design:
  - Raw ID returned from `preview_order` is captured ONLY into
    `AgentTurnResult.client_confirmation_id` (`repr=False`), NEVER into LLM
    messages, logs, or `ToolTraceEntry`.
  - Caller-supplied `client_confirmation_id` is passed directly to the
    authorized `place_order` MCP call without entering LLM messages or traces.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Sequence
from typing import Any

from backend.config import Settings

from agent.mcp_client import ALLOWED_MCP_TOOLS, MCPBridgeError, MCPToolBridge
from agent.prompts import build_system_instruction
from agent.providers.base import (
    LLMMessage,
    LLMProvider,
    LLMProviderError,
    ToolCall,
)
from agent.safety import (
    ConfirmationGate,
    evaluate_cart_mutation_consent,
    frame_untrusted_tool_output,
    scrub_secrets,
    scrub_structured_value,
)
from agent.types import (
    AgentTurnResult,
    ApprovalAction,
    PendingConfirmationMeta,
    ToolTraceEntry,
    UserProfileContext,
)

logger = logging.getLogger(__name__)


def _extract_untrusted_sources(tool_name: str, payload: dict[str, Any]) -> list[str]:
    sources: list[str] = []
    if tool_name == "search_restaurants":
        items = payload.get("items")
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and isinstance(item.get("id"), str):
                    sources.append(item["id"])
    elif tool_name == "get_menu":
        rest = payload.get("restaurant")
        if isinstance(rest, dict) and isinstance(rest.get("id"), str):
            sources.append(rest["id"])
    return sources


def _safe_int(value: Any, *, default: int) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    return default


def _build_pending_confirmation_meta(
    preview_payload: dict[str, Any],
    *,
    raw_confirmation_id: str,
    default_threshold: int,
) -> PendingConfirmationMeta | None:
    raw_total = preview_payload.get("total")
    if isinstance(raw_total, bool) or not isinstance(raw_total, int) or raw_total < 0:
        return None
    expires_at = preview_payload.get("expires_at")
    if not isinstance(expires_at, str) or not expires_at.strip():
        return None
    threshold = _safe_int(
        preview_payload.get("reconfirmation_threshold_inr"),
        default=default_threshold,
    )
    if threshold < 0:
        threshold = default_threshold
    requires_reconf = bool(preview_payload.get("requires_reconfirmation", False)) or (
        raw_total > threshold
    )
    digest_prefix = hashlib.sha256(raw_confirmation_id.strip().encode("utf-8")).hexdigest()[:12]
    return PendingConfirmationMeta(
        confirmation_hash_prefix=digest_prefix,
        quoted_total=raw_total,
        expires_at=expires_at.strip(),
        requires_reconfirmation=requires_reconf,
        reconfirmation_threshold_inr=threshold,
        budget_exceeded=bool(preview_payload.get("budget_exceeded", False)),
    )


def _normalize_history_message(
    msg: LLMMessage,
    *,
    extra_secrets: tuple[str, ...],
) -> LLMMessage:
    """Scrub secrets and ensure any historical `role='tool'` message stays untrusted-framed."""
    if msg.role == "tool":
        # Re-wrap unframed or tampered tool messages from history as untrusted data.
        raw_content = msg.content if isinstance(msg.content, str) else str(msg.content)
        framed = frame_untrusted_tool_output(
            tool_name=msg.tool_name or "unknown_tool",
            payload={"historical_tool_content": raw_content},
            is_error=False,
            extra_secrets=extra_secrets,
        )
        return LLMMessage(
            role="tool",
            content=framed.json_text,
            tool_call_id=msg.tool_call_id,
            tool_name=msg.tool_name,
        )
    return LLMMessage(
        role=msg.role,
        content=scrub_secrets(msg.content if isinstance(msg.content, str) else "", extra_secrets),
        tool_calls=tuple(
            _sanitized_tool_call_for_history(tc, extra_secrets=extra_secrets)
            for tc in msg.tool_calls
        ),
        tool_call_id=msg.tool_call_id,
        tool_name=msg.tool_name,
    )


def _sanitized_tool_call_for_history(
    tc: ToolCall,
    *,
    extra_secrets: tuple[str, ...],
) -> ToolCall:
    safe_args = scrub_structured_value(
        tc.arguments if isinstance(tc.arguments, dict) else {},
        extra_secrets=extra_secrets,
        strip_confirmation_id=True,
    )
    return ToolCall(
        id=tc.id,
        name=tc.name,
        arguments=safe_args,
        thought_signature=tc.thought_signature,
    )


class AgentOrchestrator:
    """Bounded tool-calling orchestrator layered above the authenticated `/mcp` server."""

    def __init__(
        self,
        *,
        provider: LLMProvider,
        settings: Settings,
        confirmation_gate: ConfirmationGate | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        self._provider = provider
        self._settings = settings
        self._confirmation_gate = confirmation_gate or ConfirmationGate(
            reconfirmation_threshold_inr=settings.reconfirmation_threshold_inr
        )
        self._timeout_seconds = (
            float(timeout_seconds) if timeout_seconds is not None else float(settings.llm_timeout_seconds)
        )

    async def run_turn(
        self,
        *,
        user_text: str,
        mcp_bridge: MCPToolBridge,
        history: Sequence[LLMMessage] = (),
        profile: UserProfileContext | None = None,
        approval_action: ApprovalAction | None = None,
        client_confirmation_id: str | None = None,
        pending_confirmation: PendingConfirmationMeta | None = None,
        first_stage_completed: bool = False,
        explicit_cart_consent: bool | None = None,
        idempotency_key: str | None = None,
    ) -> AgentTurnResult:
        """Execute one bounded, safety-gated conversational turn over MCP."""
        secrets_list: list[str] = [mcp_bridge.bearer_token]
        if isinstance(client_confirmation_id, str) and client_confirmation_id.strip():
            secrets_list.append(client_confirmation_id.strip())
        if self._settings.llm_api_key:
            secrets_list.append(self._settings.llm_api_key)
        if self._settings.gemini_api_key:
            secrets_list.append(self._settings.gemini_api_key)

        tool_trace: list[ToolTraceEntry] = []
        safety_notices: list[str] = []
        seen_notices: set[str] = set()
        untrusted_sources: list[str] = []
        seen_sources: set[str] = set()
        captured_confirmation_id: str | None = None
        captured_meta: PendingConfirmationMeta | None = pending_confirmation
        requires_confirmation = False
        requires_reconfirmation = bool(
            pending_confirmation.requires_reconfirmation if pending_confirmation else False
        )
        tool_call_count = 0

        def _add_notice(notice: str) -> None:
            cleaned = scrub_secrets(notice, tuple(secrets_list))
            if cleaned and cleaned not in seen_notices:
                seen_notices.add(cleaned)
                safety_notices.append(cleaned)

        def _add_source(source_id: str) -> None:
            if source_id and source_id not in seen_sources:
                seen_sources.add(source_id)
                untrusted_sources.append(source_id)

        def _result(
            reply: str,
            *,
            halted_reason: str | None = None,
        ) -> AgentTurnResult:
            return AgentTurnResult(
                reply=scrub_secrets(reply, tuple(secrets_list)),
                tool_trace=tuple(tool_trace),
                pending_confirmation=captured_meta,
                client_confirmation_id=captured_confirmation_id,
                requires_confirmation=requires_confirmation,
                requires_reconfirmation=requires_reconfirmation,
                safety_notices=tuple(safety_notices),
                untrusted_sources_seen=tuple(untrusted_sources),
                provider=self._provider.provider_name,
                model=self._provider.model_name,
                halted_reason=halted_reason,
            )

        try:
            async with mcp_bridge:
                caller_profile = (
                    profile if profile is not None else await mcp_bridge.fetch_user_profile()
                )
                tools = await mcp_bridge.list_tools()

                system_instruction = build_system_instruction(
                    caller_profile,
                    has_pending_confirmation=(captured_meta is not None),
                    requires_reconfirmation=requires_reconfirmation,
                )

                messages: list[LLMMessage] = [
                    _normalize_history_message(m, extra_secrets=tuple(secrets_list))
                    for m in history
                ]
                messages.append(
                    LLMMessage(
                        role="user",
                        content=scrub_secrets(user_text.strip(), tuple(secrets_list)),
                    )
                )

                for _turn in range(self._settings.llm_max_turns):
                    try:
                        llm_resp = await asyncio.wait_for(
                            self._provider.generate(
                                system_instruction=system_instruction,
                                messages=tuple(messages),
                                tools=tools,
                                temperature=0.0,
                            ),
                            timeout=self._timeout_seconds,
                        )
                    except TimeoutError:
                        logger.warning(
                            "LLM provider timed out after %.1fs (turn=%d, provider=%s)",
                            self._timeout_seconds,
                            _turn + 1,
                            self._provider.provider_name,
                        )
                        return _result(
                            "The assistant timed out while generating a response. Please try again.",
                            halted_reason="provider_timeout",
                        )
                    except LLMProviderError:
                        return _result(
                            "The assistant provider could not process this request right now.",
                            halted_reason="provider_error",
                        )
                    except Exception as exc:
                        logger.error("Unexpected LLM provider error: %s", type(exc).__name__)
                        return _result(
                            "An unexpected assistant error occurred. Please try again.",
                            halted_reason="provider_error",
                        )

                    if not llm_resp.tool_calls:
                        return _result(llm_resp.content)

                    # Append sanitized assistant tool-call message (raw confirmation_id stripped).
                    sanitized_calls = tuple(
                        _sanitized_tool_call_for_history(tc, extra_secrets=tuple(secrets_list))
                        for tc in llm_resp.tool_calls
                    )
                    messages.append(
                        LLMMessage(
                            role="assistant",
                            content=scrub_secrets(llm_resp.content, tuple(secrets_list)),
                            tool_calls=sanitized_calls,
                        )
                    )

                    for tc in llm_resp.tool_calls:
                        if tool_call_count >= self._settings.llm_max_tool_calls:
                            _add_notice(
                                f"Stopped execution after reaching max tool call limit ({self._settings.llm_max_tool_calls})."
                            )
                            return _result(
                                "I reached the maximum number of tool steps for this turn without "
                                "completing further actions. Please refine your request.",
                                halted_reason="max_tool_calls_exceeded",
                            )
                        tool_call_count += 1

                        # 1. Strict 8-tool allowlist check.
                        if tc.name not in ALLOWED_MCP_TOOLS:
                            err_payload = {
                                "ok": False,
                                "error": {
                                    "code": "TOOL_NOT_ALLOWED",
                                    "category": "authorization_error",
                                    "message": f"Tool {tc.name!r} is not allowed.",
                                    "status_code": 403,
                                },
                            }
                            tool_trace.append(
                                ToolTraceEntry(
                                    tool_call_id=tc.id,
                                    name=tc.name,
                                    is_error=True,
                                    blocked_by_gate=True,
                                    error_code="TOOL_NOT_ALLOWED",
                                    status_code=403,
                                )
                            )
                            framed = frame_untrusted_tool_output(
                                tool_name=tc.name,
                                payload=err_payload,
                                is_error=True,
                                extra_secrets=tuple(secrets_list),
                            )
                            messages.append(
                                LLMMessage(
                                    role="tool",
                                    tool_call_id=tc.id,
                                    tool_name=tc.name,
                                    content=framed.json_text,
                                )
                            )
                            continue

                        # 2. Validate arguments structure.
                        if not isinstance(tc.arguments, dict):
                            err_payload = {
                                "ok": False,
                                "error": {
                                    "code": "INVALID_TOOL_ARGUMENTS",
                                    "category": "validation_error",
                                    "message": "Tool arguments must be a JSON object.",
                                    "status_code": 422,
                                },
                            }
                            tool_trace.append(
                                ToolTraceEntry(
                                    tool_call_id=tc.id,
                                    name=tc.name,
                                    is_error=True,
                                    blocked_by_gate=True,
                                    error_code="INVALID_TOOL_ARGUMENTS",
                                    status_code=422,
                                )
                            )
                            framed = frame_untrusted_tool_output(
                                tool_name=tc.name,
                                payload=err_payload,
                                is_error=True,
                                extra_secrets=tuple(secrets_list),
                            )
                            messages.append(
                                LLMMessage(
                                    role="tool",
                                    tool_call_id=tc.id,
                                    tool_name=tc.name,
                                    content=framed.json_text,
                                )
                            )
                            continue

                        exec_args: dict[str, Any] = dict(tc.arguments)

                        # 3. Deterministic cart-mutation consent gate.
                        cart_decision = evaluate_cart_mutation_consent(
                            tool_name=tc.name,
                            user_text=user_text,
                            explicit_cart_consent=explicit_cart_consent,
                        )
                        if not cart_decision.allowed:
                            _add_notice(cart_decision.message)
                            err_payload = {
                                "ok": False,
                                "error": {
                                    "code": cart_decision.code,
                                    "category": "authorization_error",
                                    "message": cart_decision.message,
                                    "status_code": cart_decision.status_code,
                                },
                            }
                            tool_trace.append(
                                ToolTraceEntry(
                                    tool_call_id=tc.id,
                                    name=tc.name,
                                    is_error=True,
                                    blocked_by_gate=True,
                                    error_code=cart_decision.code,
                                    status_code=cart_decision.status_code,
                                )
                            )
                            framed = frame_untrusted_tool_output(
                                tool_name=tc.name,
                                payload=err_payload,
                                is_error=True,
                                extra_secrets=tuple(secrets_list),
                            )
                            messages.append(
                                LLMMessage(
                                    role="tool",
                                    tool_call_id=tc.id,
                                    tool_name=tc.name,
                                    content=framed.json_text,
                                )
                            )
                            continue

                        # 3.5. Prevent preview_order from invalidating an active approved confirmation.
                        if (
                            tc.name == "preview_order"
                            and approval_action in {"confirm", "reconfirm"}
                            and isinstance(client_confirmation_id, str)
                            and client_confirmation_id.strip()
                        ):
                            gate_msg = (
                                "Do not call preview_order during an active confirmation or "
                                "reconfirmation turn because it would invalidate the caller's "
                                "approved confirmation. Call place_order directly using "
                                "confirmation_id='[REDACTED]'."
                            )
                            _add_notice(gate_msg)
                            err_payload = {
                                "ok": False,
                                "error": {
                                    "code": "PREVIEW_BLOCKED_DURING_CONFIRMATION",
                                    "category": "conflict",
                                    "message": gate_msg,
                                    "status_code": 409,
                                },
                            }
                            tool_trace.append(
                                ToolTraceEntry(
                                    tool_call_id=tc.id,
                                    name=tc.name,
                                    is_error=True,
                                    blocked_by_gate=True,
                                    error_code="PREVIEW_BLOCKED_DURING_CONFIRMATION",
                                    status_code=409,
                                )
                            )
                            framed = frame_untrusted_tool_output(
                                tool_name=tc.name,
                                payload=err_payload,
                                is_error=True,
                                extra_secrets=tuple(secrets_list),
                            )
                            messages.append(
                                LLMMessage(
                                    role="tool",
                                    tool_call_id=tc.id,
                                    tool_name=tc.name,
                                    content=framed.json_text,
                                )
                            )
                            continue

                        # 4. Deterministic ConfirmationGate for place_order / cancel_order.
                        if tc.name in {"place_order", "cancel_order"}:
                            gate_decision = self._confirmation_gate.evaluate(
                                tc,
                                approval_action=approval_action,
                                client_confirmation_id=client_confirmation_id,
                                pending_confirmation=captured_meta,
                                first_stage_completed=first_stage_completed,
                            )
                            if not gate_decision.allowed:
                                _add_notice(gate_decision.message)
                                if gate_decision.code == "CONFIRMATION_REQUIRED":
                                    requires_confirmation = True
                                elif gate_decision.code == "RECONFIRMATION_REQUIRED":
                                    requires_reconfirmation = True
                                err_payload = {
                                    "ok": False,
                                    "error": {
                                        "code": gate_decision.code,
                                        "category": (
                                            "reconfirmation_required"
                                            if gate_decision.code == "RECONFIRMATION_REQUIRED"
                                            else "authorization_error"
                                        ),
                                        "message": gate_decision.message,
                                        "status_code": gate_decision.status_code,
                                    },
                                }
                                tool_trace.append(
                                    ToolTraceEntry(
                                        tool_call_id=tc.id,
                                        name=tc.name,
                                        is_error=True,
                                        blocked_by_gate=True,
                                        error_code=gate_decision.code,
                                        status_code=gate_decision.status_code,
                                    )
                                )
                                framed = frame_untrusted_tool_output(
                                    tool_name=tc.name,
                                    payload=err_payload,
                                    is_error=True,
                                    extra_secrets=tuple(secrets_list),
                                )
                                messages.append(
                                    LLMMessage(
                                        role="tool",
                                        tool_call_id=tc.id,
                                        tool_name=tc.name,
                                        content=framed.json_text,
                                    )
                                )
                                continue

                            exec_args = dict(gate_decision.sanitized_arguments or {})
                            if (
                                tc.name == "place_order"
                                and isinstance(idempotency_key, str)
                                and idempotency_key.strip()
                                and "idempotency_key" not in exec_args
                            ):
                                exec_args["idempotency_key"] = idempotency_key.strip()

                        # 5. Execute through the official MCP client bridge.
                        try:
                            mcp_res = await mcp_bridge.call_tool(tc.name, exec_args)
                        except MCPBridgeError as exc:
                            err_payload = {
                                "ok": False,
                                "error": {
                                    "code": exc.code,
                                    "category": "internal_error",
                                    "message": exc.message,
                                    "status_code": exc.status_code,
                                },
                            }
                            tool_trace.append(
                                ToolTraceEntry(
                                    tool_call_id=tc.id,
                                    name=tc.name,
                                    is_error=True,
                                    blocked_by_gate=False,
                                    error_code=exc.code,
                                    status_code=exc.status_code,
                                )
                            )
                            framed = frame_untrusted_tool_output(
                                tool_name=tc.name,
                                payload=err_payload,
                                is_error=True,
                                extra_secrets=tuple(secrets_list),
                            )
                            messages.append(
                                LLMMessage(
                                    role="tool",
                                    tool_call_id=tc.id,
                                    tool_name=tc.name,
                                    content=framed.json_text,
                                )
                            )
                            continue

                        # 6. Capture one-time client-held confirmation_id from preview_order ONLY.
                        if (
                            tc.name == "preview_order"
                            and not mcp_res.is_error
                            and isinstance(mcp_res.payload.get("confirmation_id"), str)
                        ):
                            raw_conf = mcp_res.payload["confirmation_id"].strip()
                            if raw_conf:
                                meta = _build_pending_confirmation_meta(
                                    mcp_res.payload,
                                    raw_confirmation_id=raw_conf,
                                    default_threshold=self._settings.reconfirmation_threshold_inr,
                                )
                                secrets_list.append(raw_conf)
                                if meta is not None:
                                    captured_confirmation_id = raw_conf
                                    captured_meta = meta
                                    requires_confirmation = True
                                    requires_reconfirmation = meta.requires_reconfirmation
                                else:
                                    _add_notice(
                                        "Received malformed preview_order metadata; confirmation was not issued."
                                    )

                        if (
                            tc.name == "place_order"
                            and mcp_res.is_error
                            and mcp_res.error_code == "RECONFIRMATION_REQUIRED"
                        ):
                            requires_confirmation = False
                            requires_reconfirmation = True
                            _add_notice(
                                "First confirmation recorded. A second explicit reconfirmation is required above INR 2,000."
                            )

                        # 7. Track untrusted merchant sources & supplementary injection telemetry.
                        for src_id in _extract_untrusted_sources(tc.name, mcp_res.payload):
                            _add_source(src_id)

                        framed = frame_untrusted_tool_output(
                            tool_name=tc.name,
                            payload=mcp_res.payload,
                            is_error=mcp_res.is_error,
                            extra_secrets=tuple(secrets_list),
                        )
                        if framed.injection_signals:
                            _add_notice(
                                f"Untrusted tool output from {tc.name} triggered supplementary "
                                f"injection telemetry: {', '.join(framed.injection_signals)}."
                            )

                        safe_error_code = (
                            scrub_secrets(mcp_res.error_code, tuple(secrets_list))[:128]
                            if mcp_res.error_code is not None
                            else None
                        )
                        tool_trace.append(
                            ToolTraceEntry(
                                tool_call_id=tc.id,
                                name=tc.name,
                                is_error=mcp_res.is_error,
                                blocked_by_gate=False,
                                error_code=safe_error_code,
                                status_code=mcp_res.status_code,
                                untrusted_data=True,
                            )
                        )
                        messages.append(
                            LLMMessage(
                                role="tool",
                                tool_call_id=tc.id,
                                tool_name=tc.name,
                                content=framed.json_text,
                            )
                        )

                _add_notice(
                    f"Stopped execution after reaching max LLM turn limit ({self._settings.llm_max_turns})."
                )
                return _result(
                    "I reached the maximum reasoning steps for this turn. Please clarify or continue.",
                    halted_reason="max_turns_exceeded",
                )
        except MCPBridgeError as exc:
            _add_notice(exc.message)
            return _result(
                f"Unable to reach the ordering service right now ({exc.code}).",
                halted_reason="mcp_error",
            )
