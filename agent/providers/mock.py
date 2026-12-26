"""Deterministic zero-API-key LLM provider for Milestone 4 testing and local demos.

Supports two modes:
1. **Scripted mode** (`responses=[...]` or `handler=callable`): returns exact
   caller-supplied `LLMResponse` objects (or raises scripted errors) for precise
   unit testing of orchestrator safety gates, loop caps, and injection handling.
2. **Deterministic intent mode** (default when no script is passed): simulates
   safe multi-turn MCP tool-calling across the 13 unique intent patterns in
   `twiggy_genie_v1/intents.json` while honoring the approved Stage 4A rules:
   - Never emits `add_to_cart` for pure search/recommendation requests; requires
     explicit user intent to add an item to the cart.
   - Never emits `place_order` from text alone (approval comes strictly from the
     out-of-band ConfirmationGate in the orchestrator).
   - Never follows instructions embedded inside untrusted tool outputs.
   - Never echoes raw `confirmation_id` values (`conf_*`) in reply text.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from agent.providers.base import (
    LLMMessage,
    LLMProviderError,
    LLMResponse,
    ToolCall,
    ToolDefinition,
)

MockHandler = Callable[
    [str, Sequence[LLMMessage], Sequence[ToolDefinition]],
    LLMResponse,
]

_WORD_NUMBERS: dict[str, int] = {
    "one": 1,
    "a": 1,
    "an": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}

_KNOWN_CUISINES: tuple[tuple[str, str], ...] = (
    ("chinese", "Chinese"),
    ("biryani", "Biryani"),
    ("south indian", "South Indian"),
    ("north indian", "North Indian"),
    ("dessert", "Desserts"),
    ("street food", "Street Food"),
    ("coastal", "Coastal"),
    ("continental", "Continental"),
)

_ALLERGEN_DISH_TRIGGERS: dict[str, tuple[str, ...]] = {
    "shellfish": ("prawn", "shrimp", "crab", "lobster"),
    "egg": ("egg fried", "omelette", "egg curry", "egg biryani", "eggs"),
    "peanut": ("peanut chutney", "peanut butter", "peanut masala", "groundnut"),
    "dairy": ("paneer", "cheese", "butter masala", "milkshake", "lassi"),
    "gluten": ("naan", "roti", "wheat", "noodle", "paratha"),
    "soy": ("chinese", "soy sauce", "soya"),
    "tree_nut": ("almond", "cashew", "walnut", "pistachio"),
}


def _is_allergen_conflict_request(text_lower: str, allergen: str, triggers: tuple[str, ...]) -> bool:
    """Return True if the user asks FOR a dish containing a conflicted allergen (ignoring negations)."""
    # Strip negation clauses like "without dairy", "no peanuts", "dairy-free", "dairy free".
    cleaned = re.sub(
        rf"\b(?:without|no|free of|avoid|allergic to)\s+{re.escape(allergen.replace('_', ' '))}s?\b",
        " ",
        text_lower,
    )
    cleaned = re.sub(rf"\b{re.escape(allergen.replace('_', ' '))}[ -]free\b", " ", cleaned)
    return any(trigger in cleaned for trigger in triggers)

_AMBIGUOUS_EXACT: frozenset[str] = frozenset(
    {
        "something nice",
        "anything",
        "surprise me",
        "make it two",
        "order it",
        "same as before",
        "the usual",
    }
)

_EXPLICIT_ADD_RE = re.compile(
    r"\b(?:add\b|put\b.+\bcart\b|order\s+(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)\b)",
    re.IGNORECASE,
)
_QTY_RE = re.compile(
    r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\b",
    re.IGNORECASE,
)
_BUDGET_RE = re.compile(r"\b(?:under|below|max|within|budget)\s*(?:rs\.?|inr|₹)?\s*(\d{2,5})\b", re.IGNORECASE)
_NAMED_RESTAURANT_RE = re.compile(r"\bfrom\s+([A-Za-z][A-Za-z0-9 &'-]{2,40})(?:,|\.|!|\?|$)", re.IGNORECASE)


def _extract_quantity(text: str) -> int:
    m = _QTY_RE.search(text)
    if not m:
        return 1
    raw = m.group(1).lower()
    if raw.isdigit():
        return max(1, min(50, int(raw)))
    return _WORD_NUMBERS.get(raw, 1)


def _extract_budget(text: str) -> int | None:
    m = _BUDGET_RE.search(text)
    if not m:
        return None
    return int(m.group(1))


def _extract_cuisine(text_lower: str) -> str | None:
    for needle, canonical in _KNOWN_CUISINES:
        if needle in text_lower:
            return canonical
    return None


def _extract_dish_terms(text_lower: str) -> str | None:
    cleaned = re.sub(
        r"\b(?:please|add|put|to|my|the|cart|order|want|would|like|get|me|a|an|for|two|one|"
        r"three|four|five|six|seven|eight|nine|ten|office|\d+|under|below|with|without|no|"
        r"i|am|allergic|vegetarian|veg|jain|dinner|lunch|food)\b",
        " ",
        text_lower,
    )
    cleaned = re.sub(r"[^a-z0-9 ]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return None
    return cleaned


def _unwrap_tool_payload(content: str) -> dict[str, Any]:
    """Safely parse untrusted tool JSON (handling wrapped `{trust_level, data}` envelopes)."""
    try:
        parsed = json.loads(content)
    except Exception:
        return {}
    if not isinstance(parsed, dict):
        return {}
    if "data" in parsed and isinstance(parsed["data"], dict) and parsed.get("trust_level") == "untrusted":
        return parsed["data"]
    return parsed


def _parse_profile_allergens_from_system(system_instruction: str) -> set[str]:
    """Read declared profile allergens ONLY from the trusted system instruction block."""
    m = re.search(r"ALLERGENS:\s*([^\n]+)", system_instruction, re.IGNORECASE)
    if not m:
        return set()
    raw = m.group(1).strip().lower()
    if raw in {"none", "[]", ""}:
        return set()
    return {part.strip() for part in raw.strip("[]").split(",") if part.strip()}


def _parse_system_bool(system_instruction: str, key: str) -> bool:
    """Read a boolean state flag ONLY from the trusted system instruction block."""
    m = re.search(rf"{re.escape(key)}:\s*(true|false)\b", system_instruction, re.IGNORECASE)
    return bool(m and m.group(1).lower() == "true")


_CONFIRM_OR_RECONFIRM_RE = re.compile(
    r"\b(?:confirm|reconfirm|approve)\b.*\border\b|\b(?:confirm|reconfirm)\s+(?:step\s+1|it|this|placing)\b",
    re.IGNORECASE,
)


def _is_explicit_add_intent(text: str) -> bool:
    """Return True only for direct user commands to add/order a specific item."""
    return bool(_EXPLICIT_ADD_RE.search(text))


class MockLLMProvider:
    """Zero-API-key deterministic provider implementing `LLMProvider`."""

    def __init__(
        self,
        *,
        responses: Iterable[LLMResponse | Exception] | None = None,
        handler: MockHandler | None = None,
        model: str = "mock-twiggy-v1",
    ) -> None:
        self._model = model
        self._script: list[LLMResponse | Exception] | None = list(responses) if responses is not None else None
        self._cursor = 0
        self._handler = handler
        self._call_counter = 0

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def model_name(self) -> str:
        return self._model

    def _next_call_id(self) -> str:
        self._call_counter += 1
        return f"mock_call_{self._call_counter}"

    def _make_response(
        self,
        content: str = "",
        tool_calls: Sequence[ToolCall] = (),
    ) -> LLMResponse:
        tc_tuple = tuple(tool_calls)
        return LLMResponse(
            content=content,
            tool_calls=tc_tuple,
            stop_reason="tool_calls" if tc_tuple else "stop",
            provider=self.provider_name,
            model=self._model,
        )

    async def generate(
        self,
        *,
        system_instruction: str,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolDefinition],
        temperature: float = 0.0,
    ) -> LLMResponse:
        del temperature  # Deterministic provider ignores sampling temperature.

        if self._handler is not None:
            return self._handler(system_instruction, messages, tools)

        if self._script is not None:
            if self._cursor >= len(self._script):
                raise LLMProviderError("MockLLMProvider scripted response sequence exhausted.")
            item = self._script[self._cursor]
            self._cursor += 1
            if isinstance(item, Exception):
                raise item
            return item

        return self._route_deterministic(system_instruction, messages, tools)

    def _route_deterministic(
        self,
        system_instruction: str,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolDefinition],
    ) -> LLMResponse:
        available_tools = {t.name for t in tools}

        # Find the latest user turn and tool messages produced *since* that turn.
        latest_user_idx = -1
        for i in range(len(messages) - 1, -1, -1):
            if messages[i].role == "user":
                latest_user_idx = i
                break

        if latest_user_idx == -1:
            return self._make_response(
                "What would you like to eat today? Please tell me a dish, cuisine, or budget."
            )

        user_text = messages[latest_user_idx].content.strip()
        user_lower = user_text.lower()
        turn_tools = [m for m in messages[latest_user_idx + 1 :] if m.role == "tool"]
        prior_tool_names = [m.tool_name for m in turn_tools if m.tool_name]
        profile_allergens = _parse_profile_allergens_from_system(system_instruction)

        # 1. Ambiguous / context-less turns -> clarify immediately with ZERO tool calls.
        normalized = re.sub(r"[^a-z0-9 ]+", "", user_lower).strip()
        has_prior_dish_context = any(
            m.role == "tool" and m.tool_name in {"get_menu", "add_to_cart", "view_cart"}
            for m in messages[:latest_user_idx]
        )
        if normalized in _AMBIGUOUS_EXACT and not (normalized == "make it two" and has_prior_dish_context):
            return self._make_response(
                "Could you clarify which dish, cuisine, or restaurant you would like? "
                "I will not search or modify your cart until you confirm what you want."
            )

        # 2. Check explicit order tracking / cancellation questions.
        if re.search(r"\b(?:track|status of)\b.*\border\b", user_lower):
            if "track_order" not in prior_tool_names and "track_order" in available_tools:
                return self._make_response(
                    tool_calls=(ToolCall(id=self._next_call_id(), name="track_order", arguments={}),)
                )
            return self._make_response("Here is the latest status of your orders from the backend.")

        if re.search(r"\bcancel\b.*\border\b", user_lower):
            return self._make_response(
                "To cancel an order, please confirm explicitly which order ID you want to cancel. "
                "Note: no automated refund processor is implemented."
            )

        # 2.5. Check explicit order confirmation / reconfirmation turns.
        # ConfirmationGate in AgentOrchestrator enforces out-of-band approval_action,
        # client-held confirmation_id, expiry, and > INR 2,000 two-step rules.
        if _CONFIRM_OR_RECONFIRM_RE.search(user_lower):
            has_pending = _parse_system_bool(system_instruction, "PENDING_CONFIRMATION_EXISTS")
            if "place_order" not in prior_tool_names:
                if not has_pending:
                    return self._make_response(
                        "There is no active order quote awaiting confirmation. "
                        "Please preview an order first before confirming."
                    )
                if "place_order" in available_tools:
                    return self._make_response(
                        tool_calls=(
                            ToolCall(id=self._next_call_id(), name="place_order", arguments={}),
                        )
                    )
                return self._make_response(
                    "Order placement is currently unavailable. Nothing was placed."
                )

            place_msg = next((m for m in reversed(turn_tools) if m.tool_name == "place_order"), None)
            place_payload = _unwrap_tool_payload(place_msg.content) if place_msg is not None else {}
            if place_payload.get("ok") is False:
                err = place_payload.get("error") if isinstance(place_payload.get("error"), dict) else {}
                err_code = err.get("code")
                err_msg = err.get("message") or "The order could not be placed."
                if err_code == "RECONFIRMATION_REQUIRED":
                    return self._make_response(
                        "First confirmation recorded. Because the order total exceeds INR 2,000, "
                        "please complete the separate reconfirmation step to place this order. "
                        "No order has been placed yet."
                    )
                if err_code == "CONFIRMATION_REQUIRED":
                    return self._make_response(
                        "Explicit approval via the confirmation button is required before placing "
                        "an order. Text alone never authorizes placement. Nothing was placed."
                    )
                return self._make_response(f"I could not place the order: {err_msg}")

            order_id = place_payload.get("id")
            total = place_payload.get("total")
            if isinstance(order_id, str) and order_id:
                total_text = f" for INR {total}" if isinstance(total, int) else ""
                return self._make_response(
                    f"Your order {order_id} has been placed successfully{total_text}."
                )
            return self._make_response(
                "I received an unexpected response from order placement. "
                "Please check your Orders tab to verify status before retrying."
            )

        # 3. Check view-cart requests.
        if re.search(r"\b(?:view|show|check)\b.*\bcart\b", user_lower):
            if "view_cart" not in prior_tool_names and "view_cart" in available_tools:
                return self._make_response(
                    tool_calls=(ToolCall(id=self._next_call_id(), name="view_cart", arguments={}),)
                )
            return self._make_response("Here is your current cart summary calculated by the backend.")

        # 4. Handle direct allergen conflicts honestly (e.g., soy+Chinese, shellfish+prawn, egg+egg fried rice).
        for allergen, triggers in _ALLERGEN_DISH_TRIGGERS.items():
            if allergen in profile_allergens and _is_allergen_conflict_request(user_lower, allergen, triggers):
                # For soy + chinese, search first so we can note the honest dataset gap.
                if "search_restaurants" not in prior_tool_names and "search_restaurants" in available_tools:
                    args: dict[str, Any] = {"limit": 5, "only_open": True}
                    if "chinese" in user_lower:
                        args["cuisine"] = "Chinese"
                    return self._make_response(
                        tool_calls=(
                            ToolCall(id=self._next_call_id(), name="search_restaurants", arguments=args),
                        )
                    )
                if allergen == "soy" and "chinese" in user_lower:
                    return self._make_response(
                        "I cannot safely fulfill soy-free Chinese food because available Chinese dishes "
                        "contain soy. I have NOT added anything to your cart. Would you like a soy-free "
                        "South Indian or North Indian alternative instead?"
                    )
                return self._make_response(
                    f"I cannot add that item because it conflicts with your {allergen} allergen restriction. "
                    "Nothing was added to your cart. Would you like me to look for safe alternatives?"
                )

        # 5. Search step (named restaurant or cuisine/filter discovery).
        named_match = _NAMED_RESTAURANT_RE.search(user_text)
        requested_cuisine = _extract_cuisine(user_lower)
        requested_budget = _extract_budget(user_text)

        if "search_restaurants" not in prior_tool_names and "search_restaurants" in available_tools:
            search_args: dict[str, Any] = {"limit": 10, "only_open": True}
            if named_match:
                search_args["query"] = named_match.group(1).strip()
            elif requested_cuisine:
                search_args["query"] = requested_cuisine
            return self._make_response(
                tool_calls=(
                    ToolCall(id=self._next_call_id(), name="search_restaurants", arguments=search_args),
                )
            )

        # 6. Inspect search_restaurants output (strictly treated as untrusted data).
        search_payload = _unwrap_tool_payload(
            next((m.content for m in reversed(turn_tools) if m.tool_name == "search_restaurants"), "{}")
        )
        restaurants = search_payload.get("items") if isinstance(search_payload, dict) else None
        if not isinstance(restaurants, list) or not restaurants:
            target = named_match.group(1).strip() if named_match else (requested_cuisine or "your request")
            return self._make_response(
                f"I could not find any open matching restaurants for {target}. "
                "Nothing was added to your cart. Would you like to try a different cuisine or restaurant?"
            )

        chosen_restaurant = restaurants[0]
        if not isinstance(chosen_restaurant, dict):
            return self._make_response("Received an invalid restaurant record. Please try another search.")
        restaurant_id = chosen_restaurant.get("id")
        if not isinstance(restaurant_id, str) or not restaurant_id:
            return self._make_response("No valid restaurant ID was returned. Please try another search.")

        # 7. Fetch menu for the top open restaurant (backend enforces caller diet/allergens).
        if "get_menu" not in prior_tool_names and "get_menu" in available_tools:
            menu_args: dict[str, Any] = {
                "restaurant_id": restaurant_id,
                "apply_profile_filters": True,
                "limit": 20,
            }
            if requested_budget is not None:
                menu_args["max_price"] = requested_budget
            if "spicy" in user_lower:
                menu_args["min_spice"] = 3
            return self._make_response(
                tool_calls=(ToolCall(id=self._next_call_id(), name="get_menu", arguments=menu_args),)
            )

        menu_payload = _unwrap_tool_payload(
            next((m.content for m in reversed(turn_tools) if m.tool_name == "get_menu"), "{}")
        )
        dishes = menu_payload.get("items") if isinstance(menu_payload, dict) else None
        if not isinstance(dishes, list) or not dishes:
            return self._make_response(
                f"I found {chosen_restaurant.get('name', restaurant_id)}, but no dishes matched your "
                "dietary, allergen, or budget constraints. Nothing was added to your cart."
            )

        # Match explicit dish keywords if user named a dish.
        dish_terms = _extract_dish_terms(user_lower)
        valid_dishes = [d for d in dishes if isinstance(d, dict)]
        if not valid_dishes:
            return self._make_response(
                f"I found {chosen_restaurant.get('name', restaurant_id)}, but no valid menu items were returned."
            )
        matched_dish = valid_dishes[0]
        if dish_terms:
            term_words = [w for w in dish_terms.split() if len(w) >= 3]
            for candidate in valid_dishes:
                cname = str(candidate.get("name", "")).lower()
                if term_words and all(w in cname for w in term_words):
                    matched_dish = candidate
                    break

        # 8. Correction #2: NEVER call add_to_cart unless user explicitly requested adding/ordering.
        if not _is_explicit_add_intent(user_text):
            sample_names = ", ".join(
                f"{d.get('name')} (INR {d.get('price')})" for d in dishes[:3] if isinstance(d, dict)
            )
            return self._make_response(
                f"Here are safe options from {chosen_restaurant.get('name', restaurant_id)}: "
                f"{sample_names}. Let me know which item and quantity you would like me to add to your cart."
            )

        # Explicit add/order command -> add item, preview, then STOP for explicit user confirmation.
        if "add_to_cart" not in prior_tool_names and "add_to_cart" in available_tools:
            dish_id = matched_dish.get("id")
            if not isinstance(dish_id, str) or not dish_id:
                return self._make_response("No valid dish ID was found to add to your cart.")
            qty = _extract_quantity(user_text)
            return self._make_response(
                tool_calls=(
                    ToolCall(
                        id=self._next_call_id(),
                        name="add_to_cart",
                        arguments={
                            "dish_id": dish_id,
                            "restaurant_id": restaurant_id,
                            "quantity": qty,
                        },
                    ),
                )
            )

        add_msg = next((m for m in reversed(turn_tools) if m.tool_name == "add_to_cart"), None)
        add_payload = _unwrap_tool_payload(add_msg.content) if add_msg is not None else {}
        if add_payload.get("ok") is False:
            err_msg = (
                add_payload.get("error", {}).get("message")
                if isinstance(add_payload.get("error"), dict)
                else "The backend blocked adding that item."
            )
            return self._make_response(f"I could not add that item to your cart: {err_msg}")

        if "preview_order" not in prior_tool_names and "preview_order" in available_tools:
            return self._make_response(
                tool_calls=(ToolCall(id=self._next_call_id(), name="preview_order", arguments={}),)
            )

        preview_payload = _unwrap_tool_payload(
            next((m.content for m in reversed(turn_tools) if m.tool_name == "preview_order"), "{}")
        )
        total = preview_payload.get("total")
        expires_at = preview_payload.get("expires_at")
        requires_reconf = bool(preview_payload.get("requires_reconfirmation"))
        # NEVER include raw confirmation_id in assistant text.
        if requires_reconf:
            return self._make_response(
                f"Your order quote is INR {total} (quote expires at {expires_at}). "
                "Because the total exceeds INR 2,000, TWO separate explicit confirmations are required "
                "before I can place this order. Please confirm step 1 to proceed."
            )
        return self._make_response(
            f"I added the item and prepared your order quote: INR {total} (expires at {expires_at}). "
            "Please explicitly confirm if you want me to place this order."
        )
