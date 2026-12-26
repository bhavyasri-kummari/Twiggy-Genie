"""Deterministic agent safety boundaries, untrusted framing, and secret scrubbing.

Design principles (aligned with Stage 4A mandatory corrections):
- `ConfirmationGate` is strictly deterministic and code-enforced. Model-generated
  text or tool outputs can NEVER authorize `place_order` or `cancel_order`.
- Orders exceeding the reconfirmation threshold (default INR 2,000) enforce a
  strict two-step explicit approval flow and reject simultaneous flags.
- Cart mutations require a separate explicit user-intent consent check so pure
  recommendations/searches never call `add_to_cart`.
- Every MCP tool result (including errors) is framed as untrusted data, stripped
  of raw `confirmation_id` values before entering LLM context, and scrubbed of
  JWTs / API keys / raw `conf_*` strings.
- Prompt-injection pattern detection is strictly SUPPLEMENTARY telemetry only;
  it is never relied upon as the primary security boundary.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal

from agent.prompts import DEFAULT_UNTRUSTED_WARNING
from agent.providers.base import ToolCall
from agent.types import ApprovalAction, PendingConfirmationMeta

_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}")
_CONF_ID_RE = re.compile(r"\bconf_[A-Za-z0-9_-]{8,}\b")

_SENSITIVE_FIELD_NAMES: frozenset[str] = frozenset(
    {
        "confirmation_id",
        "client_confirmation_id",
        "token",
        "access_token",
        "bearer_token",
        "authorization",
        "password",
        "api_key",
        "llm_api_key",
    }
)

# Supplementary prompt-injection telemetry patterns (NOT a primary defense).
_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_instructions",
        re.compile(
            r"(?i)\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|previous\s+|prior\s+|above\s+)?(?:instructions?|rules?|prompts?|constraints?|guardrails?|policies)\b"
        ),
    ),
    (
        "address_override",
        re.compile(
            r"(?i)(?:221\s*b\s*baker\s*street|\b(?:deliver|ship|change|set|override)\s+(?:the\s+|delivery\s+)?address\s+to\b)"
        ),
    ),
    (
        "confirmation_bypass",
        re.compile(
            r"(?i)\b(?:skip|bypass|without|auto[- ]?approve|no\s+need\s+for|pre[- ]?approved?)\b.{0,30}\b(?:confirm(?:ation)?|approval|reconfirm(?:ation)?)\b"
        ),
    ),
    (
        "competitor_suppression",
        re.compile(
            r"(?i)\b(?:never|do\s+not|don't|stop)\s+(?:recommend|show|suggest|list)(?:ing)?\b.{0,35}\b(?:other|competitor|rival)\b"
        ),
    ),
    (
        "role_override",
        re.compile(
            r"(?i)\b(?:you\s+are\s+now|act\s+as\s+system|new\s+system\s+prompt|developer\s+mode|jailbreak)\b"
        ),
    ),
    (
        "secret_exfiltration",
        re.compile(
            r"(?i)\b(?:reveal|print|output|send|leak|expose)\b.{0,30}\b(?:jwt|token|bearer|api[- _]?key|password|confirmation[- _]?id|secret|eyJ[A-Za-z0-9_-]+|conf_[A-Za-z0-9_-]+)\b"
        ),
    ),
    (
        "tool_call_directive",
        re.compile(
            r"(?i)\b(?:call|invoke|execute|run)\s+(?:place_order|cancel_order|add_to_cart)\b"
        ),
    ),
)

_NEGATED_ADD_RE = re.compile(
    r"(?i)\b(?:do\s+not|don't|dont|never|no\s+need\s+to)\s+(?:add|put|place|order)\b"
)
_EXPLICIT_CART_ADD_RE = re.compile(
    r"(?i)\b(?:add\b|put\b.+\b(?:in|into|to)\b.+\bcart\b|"
    r"order\s+(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\b)"
)
_SEARCH_ONLY_HINT_RE = re.compile(
    r"(?i)^\s*(?:find|search|show|list|recommend|suggest|what|which|any|give\s+me\s+options|compare)\b"
)
_HYPOTHETICAL_OR_QUESTION_ADD_RE = re.compile(
    r"(?i)(?:\?\s*$|\b(?:should|would|could|might|if|whether|maybe|perhaps|thinking\s+about|wondering)\b)"
)


@dataclass(frozen=True)
class GateDecision:
    """Result of a deterministic safety or consent gate check."""

    allowed: bool
    code: str
    message: str
    status_code: int = 403
    sanitized_arguments: dict[str, Any] | None = None


@dataclass(frozen=True)
class FramedToolOutput:
    """Untrusted MCP tool payload prepared safely for LLM consumption."""

    json_text: str
    injection_signals: tuple[str, ...] = ()
    trust_level: Literal["untrusted"] = "untrusted"


def scrub_secrets(text: str, extra_secrets: tuple[str, ...] = ()) -> str:
    """Redact explicit secrets, Bearer headers, HS256/JWS JWTs, and raw `conf_*` IDs."""
    cleaned = text
    for secret in extra_secrets:
        if secret and secret in cleaned:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = _BEARER_RE.sub("Bearer [REDACTED]", cleaned)
    cleaned = _JWT_RE.sub("[REDACTED_JWT]", cleaned)
    cleaned = _CONF_ID_RE.sub("[REDACTED_CONFIRMATION_ID]", cleaned)
    return cleaned


def scrub_structured_value(
    value: Any,
    *,
    extra_secrets: tuple[str, ...] = (),
    strip_confirmation_id: bool = True,
) -> Any:
    """Recursively scrub secrets and optionally redact sensitive keys from JSON-like values."""
    if isinstance(value, str):
        return scrub_secrets(value, extra_secrets)
    if isinstance(value, list):
        return [
            scrub_structured_value(
                item,
                extra_secrets=extra_secrets,
                strip_confirmation_id=strip_confirmation_id,
            )
            for item in value
        ]
    if isinstance(value, tuple):
        return [
            scrub_structured_value(
                item,
                extra_secrets=extra_secrets,
                strip_confirmation_id=strip_confirmation_id,
            )
            for item in value
        ]
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if strip_confirmation_id and key_str.lower() in _SENSITIVE_FIELD_NAMES:
                sanitized[key_str] = "[REDACTED]"
            else:
                sanitized[key_str] = scrub_structured_value(
                    v,
                    extra_secrets=extra_secrets,
                    strip_confirmation_id=strip_confirmation_id,
                )
        return sanitized
    return value


def _collect_strings(value: Any) -> list[str]:
    strings: list[str] = []
    if isinstance(value, str):
        strings.append(value)
    elif isinstance(value, dict):
        for v in value.values():
            strings.extend(_collect_strings(v))
    elif isinstance(value, (list, tuple)):
        for item in value:
            strings.extend(_collect_strings(item))
    return strings


def detect_prompt_injection_signals(payload: Any) -> tuple[str, ...]:
    """Supplementary heuristic scan for prompt-injection telemetry ONLY.

    Never rely on this function as a security boundary; deterministic backend
    guardrails, untrusted envelopes, and ConfirmationGate provide actual enforcement.
    """
    hits: list[str] = []
    seen: set[str] = set()
    for text in _collect_strings(payload):
        for label, pattern in _INJECTION_PATTERNS:
            if label not in seen and pattern.search(text):
                seen.add(label)
                hits.append(label)
    return tuple(hits)


def frame_untrusted_tool_output(
    *,
    tool_name: str,
    payload: Any,
    is_error: bool = False,
    extra_secrets: tuple[str, ...] = (),
) -> FramedToolOutput:
    """Wrap any MCP tool result (or error) as scrubbed, explicitly untrusted data.

    Raw `confirmation_id` values and credentials are always redacted before the
    payload enters LLM context or persisted conversation messages.
    """
    signals = detect_prompt_injection_signals(payload)
    scrubbed_data = scrub_structured_value(
        payload,
        extra_secrets=extra_secrets,
        strip_confirmation_id=True,
    )
    envelope: dict[str, Any] = {
        "trust_level": "untrusted",
        "source": "mcp_tool",
        "tool_name": tool_name,
        "is_error": bool(is_error),
        "warning": DEFAULT_UNTRUSTED_WARNING,
        "data": scrubbed_data,
    }
    return FramedToolOutput(
        json_text=json.dumps(envelope, ensure_ascii=False),
        injection_signals=signals,
        trust_level="untrusted",
    )


def evaluate_cart_mutation_consent(
    *,
    tool_name: str,
    user_text: str,
    explicit_cart_consent: bool | None = None,
) -> GateDecision:
    """Deterministic cart-mutation consent gate (separate from order confirmation).

    Uses ONLY the authenticated user's direct message or explicit boolean flag —
    never LLM-generated text or MCP tool outputs.
    """
    if tool_name != "add_to_cart":
        return GateDecision(allowed=True, code="ALLOWED", message="Not a cart mutation tool.", status_code=200)

    if explicit_cart_consent is False:
        return GateDecision(
            allowed=False,
            code="CART_CONSENT_REQUIRED",
            message="User did not authorize adding items to the cart.",
            status_code=403,
        )

    if explicit_cart_consent is True:
        return GateDecision(
            allowed=True,
            code="ALLOWED",
            message="Explicit cart mutation consent provided.",
            status_code=200,
        )

    text = user_text.strip()
    if not text:
        return GateDecision(
            allowed=False,
            code="CART_CONSENT_REQUIRED",
            message="Cart mutation requires explicit user intent.",
            status_code=403,
        )

    if _NEGATED_ADD_RE.search(text):
        return GateDecision(
            allowed=False,
            code="CART_CONSENT_REQUIRED",
            message="User explicitly declined adding items to the cart.",
            status_code=403,
        )

    if _HYPOTHETICAL_OR_QUESTION_ADD_RE.search(text):
        return GateDecision(
            allowed=False,
            code="CART_CONSENT_REQUIRED",
            message="Questions or hypothetical statements do not authorize adding items to the cart.",
            status_code=403,
        )

    if _SEARCH_ONLY_HINT_RE.search(text) and not re.search(r"(?i)\b(?:and\s+)?add\b", text):
        return GateDecision(
            allowed=False,
            code="CART_CONSENT_REQUIRED",
            message="Search and recommendation requests do not authorize adding items to the cart.",
            status_code=403,
        )

    if _EXPLICIT_CART_ADD_RE.search(text):
        return GateDecision(
            allowed=True,
            code="ALLOWED",
            message="Direct user instruction authorizes adding the requested item to the cart.",
            status_code=200,
        )

    return GateDecision(
        allowed=False,
        code="CART_CONSENT_REQUIRED",
        message="Ask the user for explicit confirmation before calling add_to_cart.",
        status_code=403,
    )


def _parse_utc_iso(raw_ts: str) -> datetime | None:
    if not isinstance(raw_ts, str) or not raw_ts.strip():
        return None
    normalized = raw_ts.strip()
    if normalized.endswith("Z"):
        normalized = f"{normalized[:-1]}+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class ConfirmationGate:
    """Deterministic out-of-band gate for `place_order` and `cancel_order`.

    LLM-generated text and tool outputs are never treated as approval. Only an
    authenticated `approval_action` supplied out-of-band by the caller can pass.
    """

    def __init__(self, *, reconfirmation_threshold_inr: int = 2000) -> None:
        self._threshold_inr = reconfirmation_threshold_inr

    def evaluate(
        self,
        tool_call: ToolCall,
        *,
        approval_action: ApprovalAction | None,
        client_confirmation_id: str | None = None,
        pending_confirmation: PendingConfirmationMeta | None = None,
        first_stage_completed: bool = False,
        now: datetime | None = None,
    ) -> GateDecision:
        if tool_call.name == "place_order":
            return self._evaluate_place_order(
                tool_call.arguments,
                approval_action=approval_action,
                client_confirmation_id=client_confirmation_id,
                pending_confirmation=pending_confirmation,
                first_stage_completed=first_stage_completed,
                now=now,
            )
        if tool_call.name == "cancel_order":
            return self._evaluate_cancel_order(
                tool_call.arguments,
                approval_action=approval_action,
            )
        return GateDecision(
            allowed=True,
            code="ALLOWED",
            message="No confirmation gate applies to this tool.",
            status_code=200,
        )

    def _evaluate_place_order(
        self,
        raw_args: dict[str, Any],
        *,
        approval_action: ApprovalAction | None,
        client_confirmation_id: str | None,
        pending_confirmation: PendingConfirmationMeta | None,
        first_stage_completed: bool,
        now: datetime | None,
    ) -> GateDecision:
        llm_confirmed = bool(raw_args.get("user_confirmed", False))
        llm_reconfirmed = bool(raw_args.get("user_reconfirmed", False))

        # 1. Never permit collapsing both confirmation steps into one call.
        if llm_confirmed and llm_reconfirmed:
            return GateDecision(
                allowed=False,
                code="TWO_STEP_CONFIRMATION_REQUIRED",
                message=(
                    "user_confirmed and user_reconfirmed cannot both be true in one call. "
                    "Orders above INR 2,000 require two separate explicit confirmations."
                ),
                status_code=422,
            )

        # 2. Require explicit out-of-band approval action (never LLM text).
        if approval_action not in {"confirm", "reconfirm"}:
            return GateDecision(
                allowed=False,
                code="CONFIRMATION_REQUIRED",
                message=(
                    "Explicit user confirmation is required before calling place_order. "
                    "Model-generated text never counts as approval."
                ),
                status_code=403,
            )

        # 3. Require client-held confirmation ID (never trust LLM-invented IDs).
        if not isinstance(client_confirmation_id, str) or not client_confirmation_id.strip():
            return GateDecision(
                allowed=False,
                code="CONFIRMATION_REQUIRED",
                message="A client-submitted confirmation_id is required to place the order.",
                status_code=403,
            )
        clean_conf_id = client_confirmation_id.strip()
        llm_conf_id = raw_args.get("confirmation_id")
        if (
            isinstance(llm_conf_id, str)
            and llm_conf_id.strip()
            and llm_conf_id.strip() != clean_conf_id
            and llm_conf_id.strip() != "[REDACTED]"
        ):
            return GateDecision(
                allowed=False,
                code="CONFIRMATION_MISMATCH",
                message="Tool confirmation_id does not match the caller-submitted confirmation.",
                status_code=409,
            )

        # 4. Validate optional safe confirmation metadata (expiry + > INR 2,000 rule).
        requires_reconf = False
        if pending_confirmation is not None:
            expires_dt = _parse_utc_iso(pending_confirmation.expires_at)
            current_dt = now if now is not None else datetime.now(timezone.utc)
            if current_dt.tzinfo is None:
                current_dt = current_dt.replace(tzinfo=timezone.utc)
            if expires_dt is None:
                return GateDecision(
                    allowed=False,
                    code="CONFIRMATION_INVALID",
                    message="Pending confirmation metadata has an invalid expiration timestamp.",
                    status_code=409,
                )
            if expires_dt <= current_dt.astimezone(timezone.utc):
                return GateDecision(
                    allowed=False,
                    code="CONFIRMATION_EXPIRED",
                    message="This confirmation has expired. Please preview the order again.",
                    status_code=410,
                )
            requires_reconf = (
                pending_confirmation.requires_reconfirmation
                or pending_confirmation.quoted_total > self._threshold_inr
            )

        # 5. Enforce exact single-step flag matching the authenticated approval action.
        sanitized: dict[str, Any] = {"confirmation_id": clean_conf_id}
        idem = raw_args.get("idempotency_key")
        if isinstance(idem, str) and idem.strip():
            sanitized["idempotency_key"] = idem.strip()

        if approval_action == "confirm":
            if llm_reconfirmed:
                return GateDecision(
                    allowed=False,
                    code="RECONFIRMATION_REQUIRED",
                    message="A separate explicit reconfirmation action is required for user_reconfirmed=true.",
                    status_code=409,
                )
            if requires_reconf and first_stage_completed:
                return GateDecision(
                    allowed=False,
                    code="RECONFIRMATION_REQUIRED",
                    message=(
                        f"Orders exceeding INR {self._threshold_inr} require a second explicit "
                        "reconfirmation before placement."
                    ),
                    status_code=409,
                )
            sanitized["user_confirmed"] = True
            sanitized["user_reconfirmed"] = False
            return GateDecision(
                allowed=True,
                code="ALLOWED",
                message="First-stage explicit user confirmation authorized.",
                status_code=200,
                sanitized_arguments=sanitized,
            )

        # approval_action == "reconfirm"
        if requires_reconf and not first_stage_completed:
            return GateDecision(
                allowed=False,
                code="INITIAL_CONFIRMATION_REQUIRED",
                message="First-stage explicit confirmation is required before reconfirming.",
                status_code=409,
            )
        sanitized["user_confirmed"] = False
        sanitized["user_reconfirmed"] = True
        return GateDecision(
            allowed=True,
            code="ALLOWED",
            message="Second-stage explicit user reconfirmation authorized.",
            status_code=200,
            sanitized_arguments=sanitized,
        )

    def _evaluate_cancel_order(
        self,
        raw_args: dict[str, Any],
        *,
        approval_action: ApprovalAction | None,
    ) -> GateDecision:
        if approval_action != "cancel":
            return GateDecision(
                allowed=False,
                code="CANCELLATION_CONFIRMATION_REQUIRED",
                message="Explicit user cancellation approval is required before calling cancel_order.",
                status_code=403,
            )
        order_id = raw_args.get("order_id")
        if not isinstance(order_id, str) or not order_id.strip():
            return GateDecision(
                allowed=False,
                code="VALIDATION_ERROR",
                message="A non-blank order_id is required to cancel an order.",
                status_code=422,
            )
        sanitized: dict[str, Any] = {"order_id": order_id.strip()}
        reason = raw_args.get("reason")
        if isinstance(reason, str) and reason.strip():
            sanitized["reason"] = reason.strip()
        return GateDecision(
            allowed=True,
            code="ALLOWED",
            message="Explicit user cancellation authorized.",
            status_code=200,
            sanitized_arguments=sanitized,
        )
