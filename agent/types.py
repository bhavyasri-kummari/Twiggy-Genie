"""Core immutable types for the Twiggy Genie AI agent layer.

Matches the verified `GET /api/auth/me` response contract (`UserProfileResponse`
in `backend/schemas.py`):
- id, diet, allergens, unverified_allergens, default_city, default_budget,
  is_eval_user, default_address (AddressSummary | None).

Confirmation ID lifecycle (client-held):
- `PendingConfirmationMeta` NEVER stores raw `confirmation_id` values.
- `AgentTurnResult.client_confirmation_id` carries the raw ID ONCE to the
  authenticated caller (with `repr=False`) and must never be persisted in
  conversation messages, audit logs, or LLM context.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

DietType = Literal["veg", "jain", "eggetarian", "nonveg"]
ApprovalAction = Literal["confirm", "reconfirm", "cancel"]

_VALID_DIETS: frozenset[str] = frozenset({"veg", "jain", "eggetarian", "nonveg"})


@dataclass(frozen=True)
class UserProfileContext:
    """Validated snapshot of the authenticated caller's `GET /api/auth/me` profile."""

    id: str
    diet: DietType
    allergens: tuple[str, ...]
    unverified_allergens: tuple[str, ...]
    default_city: str
    default_budget: int | None
    is_eval_user: bool
    has_default_address: bool = False
    default_address_id: str | None = None
    default_address_city: str | None = None

    @classmethod
    def from_api_response(cls, data: dict[str, Any]) -> "UserProfileContext":
        """Strictly parse a `GET /api/auth/me` JSON payload without inventing defaults."""
        if not isinstance(data, dict):
            raise ValueError("User profile payload must be a JSON object.")

        user_id = data.get("id")
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("User profile is missing a valid 'id'.")

        diet = data.get("diet")
        if diet not in _VALID_DIETS:
            raise ValueError(f"User profile has unsupported 'diet': {diet!r}.")

        allergens_raw = data.get("allergens")
        unverified_raw = data.get("unverified_allergens")
        if not isinstance(allergens_raw, list) or not all(isinstance(x, str) for x in allergens_raw):
            raise ValueError("User profile 'allergens' must be a list of strings.")
        if not isinstance(unverified_raw, list) or not all(isinstance(x, str) for x in unverified_raw):
            raise ValueError("User profile 'unverified_allergens' must be a list of strings.")

        default_city = data.get("default_city")
        if not isinstance(default_city, str) or not default_city.strip():
            raise ValueError("User profile is missing a valid 'default_city'.")

        budget = data.get("default_budget")
        if budget is not None and (isinstance(budget, bool) or not isinstance(budget, int) or budget <= 0):
            raise ValueError("User profile 'default_budget' must be a positive integer or null.")

        is_eval_user = data.get("is_eval_user")
        if not isinstance(is_eval_user, bool):
            raise ValueError("User profile 'is_eval_user' must be a boolean.")

        default_addr = data.get("default_address")
        has_addr = False
        addr_id: str | None = None
        addr_city: str | None = None
        if default_addr is not None:
            if not isinstance(default_addr, dict):
                raise ValueError("User profile 'default_address' must be an object or null.")
            raw_addr_id = default_addr.get("id")
            raw_addr_city = default_addr.get("city")
            if not isinstance(raw_addr_id, str) or not raw_addr_id.strip():
                raise ValueError("User profile 'default_address.id' must be a non-empty string.")
            if not isinstance(raw_addr_city, str) or not raw_addr_city.strip():
                raise ValueError("User profile 'default_address.city' must be a non-empty string.")
            has_addr = True
            addr_id = raw_addr_id
            addr_city = raw_addr_city

        return cls(
            id=user_id,
            diet=diet,  # type: ignore[arg-type]
            allergens=tuple(allergens_raw),
            unverified_allergens=tuple(unverified_raw),
            default_city=default_city,
            default_budget=budget,
            is_eval_user=is_eval_user,
            has_default_address=has_addr,
            default_address_id=addr_id,
            default_address_city=addr_city,
        )


@dataclass(frozen=True)
class ToolTraceEntry:
    """Sanitized summary of one attempted MCP tool call (never contains JWT or raw confirmation ID)."""

    tool_call_id: str
    name: str
    is_error: bool
    blocked_by_gate: bool = False
    error_code: str | None = None
    status_code: int | None = None
    untrusted_data: bool = True


@dataclass(frozen=True)
class PendingConfirmationMeta:
    """Safe metadata about a previewed confirmation (NEVER contains the raw confirmation_id)."""

    confirmation_hash_prefix: str | None
    quoted_total: int
    expires_at: str
    requires_reconfirmation: bool
    reconfirmation_threshold_inr: int
    budget_exceeded: bool = False


@dataclass(frozen=True)
class AgentTurnResult:
    """Result returned by `AgentOrchestrator.run_turn()`.

    `client_confirmation_id` is excluded from `repr()` and returned ONLY once
    to the authenticated client after `preview_order`; callers must never log
    or persist it in conversation messages, audit logs, or LLM context.
    """

    reply: str
    tool_trace: tuple[ToolTraceEntry, ...] = ()
    pending_confirmation: PendingConfirmationMeta | None = None
    client_confirmation_id: str | None = field(default=None, repr=False)
    requires_confirmation: bool = False
    requires_reconfirmation: bool = False
    safety_notices: tuple[str, ...] = ()
    untrusted_sources_seen: tuple[str, ...] = ()
    provider: str = "none"
    model: str = ""
    halted_reason: str | None = None
