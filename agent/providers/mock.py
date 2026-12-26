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

# Exact 8 canonical `cuisine` values verified in `twiggy_genie_v1/restaurants.json`.
_KNOWN_CUISINES: tuple[tuple[str, str], ...] = (
    ("biryani", "Biryani"),
    ("chinese", "Chinese"),
    ("desserts", "Desserts"),
    ("dessert", "Desserts"),
    ("healthy", "Healthy"),
    ("north indian", "North Indian"),
    ("seafood", "Seafood"),
    ("south indian", "South Indian"),
    ("street food", "Street Food"),
)

# Canonical dish names matching dataset cuisines are still dishes, not proof of restaurant cuisine.
_KNOWN_CITIES: frozenset[str] = frozenset(
    {"Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"}
)
_KNOWN_CITIES_LOWER: dict[str, str] = {c.lower(): c for c in _KNOWN_CITIES}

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


def _normalize_dish_word(word: str) -> str:
    """Normalize simple English plural forms while preserving dish identity & variants."""
    w = word.strip().lower()
    if len(w) > 4 and w.endswith("ies") and w != "brownies":
        return f"{w[:-3]}y"
    if len(w) > 4 and w.endswith(("ches", "shes", "xes", "zes")):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us")):
        return w[:-1]
    return w


def _normalize_dish_phrase(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9 ]+", " ", text.lower())
    tokens = [_normalize_dish_word(t) for t in cleaned.split() if t]
    return " ".join(tokens)


def _extract_dish_terms(text_lower: str) -> str | None:
    # Strip trailing restaurant clause ("from ...") before isolating dish words.
    without_rest = _NAMED_RESTAURANT_RE.sub(" ", text_lower)
    cleaned = re.sub(
        r"\b(?:please|add|put|to|my|the|cart|order|want|would|like|get|me|a|an|for|two|one|"
        r"three|four|five|six|seven|eight|nine|ten|office|\d+|under|below|with|without|no|"
        r"i|am|allergic|vegetarian|veg|jain|dinner|lunch|food|in|of|at|from|this|that)\b",
        " ",
        without_rest,
    )
    normalized = _normalize_dish_phrase(cleaned)
    return normalized or None


def _match_requested_dish(
    valid_dishes: Sequence[dict[str, Any]],
    dish_terms: str,
) -> tuple[dict[str, Any] | None, list[str]]:
    """Match an explicitly requested dish safely without ever falling back to valid_dishes[0].

    Returns:
      - `(dish, [])` when uniquely matched (exact normalized match preferred over partial,
        and identical-name dataset duplicates collapsed to one logical dish option).
      - `(None, candidate_names)` when multiple distinct dish names/variants are ambiguous.
      - `(None, [])` when no dish matches the requested terms.
    """
    norm_request = _normalize_dish_phrase(dish_terms)
    req_tokens = [t for t in norm_request.split() if len(t) >= 3]
    if not req_tokens:
        return None, []

    # 1. Prefer exact normalized full-name matches.
    exact_matches: list[dict[str, Any]] = []
    for candidate in valid_dishes:
        raw_name = str(candidate.get("name", ""))
        if _normalize_dish_phrase(raw_name) == norm_request:
            exact_matches.append(candidate)
    if exact_matches:
        exact_matches.sort(key=lambda d: (-float(d.get("rating", 0.0)), str(d.get("id", ""))))
        return exact_matches[0], []

    # 2. Otherwise match candidates whose normalized tokens contain every requested token.
    partial_matches: list[dict[str, Any]] = []
    for candidate in valid_dishes:
        raw_name = str(candidate.get("name", ""))
        cand_tokens = set(_normalize_dish_phrase(raw_name).split())
        if all(tok in cand_tokens for tok in req_tokens):
            partial_matches.append(candidate)

    if not partial_matches:
        return None, []

    # Group by normalized full name so duplicate dataset rows with identical names
    # do not falsely trigger variant ambiguity.
    by_name: dict[str, dict[str, Any]] = {}
    for cand in sorted(partial_matches, key=lambda d: (-float(d.get("rating", 0.0)), str(d.get("id", "")))):
        norm_name = _normalize_dish_phrase(str(cand.get("name", "")))
        by_name.setdefault(norm_name, cand)

    if len(by_name) == 1:
        return next(iter(by_name.values())), []

    option_names = [str(d.get("name", "")) for d in by_name.values()]
    return None, option_names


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


def _collect_menu_results_by_restaurant(
    turn_messages: Sequence[LLMMessage],
    valid_restaurants: Sequence[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Map checked `restaurant_id` -> unwrapped `get_menu` payload for the current turn."""
    call_id_to_rid: dict[str, str] = {}
    for msg in turn_messages:
        if msg.role == "assistant":
            for tc in msg.tool_calls:
                if tc.name == "get_menu" and isinstance(tc.arguments, dict):
                    rid = tc.arguments.get("restaurant_id")
                    if isinstance(rid, str) and rid:
                        call_id_to_rid[tc.id] = rid

    by_rid: dict[str, dict[str, Any]] = {}
    fallback_idx = 0
    for msg in turn_messages:
        if msg.role != "tool" or msg.tool_name != "get_menu":
            continue
        payload = _unwrap_tool_payload(msg.content)
        rid = call_id_to_rid.get(msg.tool_call_id or "")
        if not rid and isinstance(payload.get("restaurant"), dict):
            payload_rid = payload["restaurant"].get("id")
            if isinstance(payload_rid, str) and payload_rid:
                rid = payload_rid
        if not rid and fallback_idx < len(valid_restaurants):
            cand_rid = valid_restaurants[fallback_idx].get("id")
            if isinstance(cand_rid, str) and cand_rid:
                rid = cand_rid
        fallback_idx += 1
        if rid:
            by_rid[rid] = payload
    return by_rid


def _parse_profile_allergens_from_system(system_instruction: str) -> set[str]:
    """Read declared profile allergens ONLY from the trusted system instruction block."""
    m = re.search(r"ALLERGENS:\s*([^\n]+)", system_instruction, re.IGNORECASE)
    if not m:
        return set()
    raw = m.group(1).strip().lower()
    if raw in {"none", "[]", ""}:
        return set()
    return {part.strip() for part in raw.strip("[]").split(",") if part.strip()}


def _parse_profile_city_from_system(system_instruction: str) -> str | None:
    """Read `DEFAULT_CITY` ONLY from the trusted system instruction block."""
    m = re.search(r"DEFAULT_CITY:\s*([^\n]+)", system_instruction, re.IGNORECASE)
    if not m:
        return None
    raw = m.group(1).strip()
    if not raw or raw.lower() in {"none", "unspecified", "unknown"}:
        return None
    return _KNOWN_CITIES_LOWER.get(raw.lower(), raw)


def _extract_city_from_text(text_lower: str) -> str | None:
    for lower_city, canonical in _KNOWN_CITIES_LOWER.items():
        if re.search(rf"\b(?:in|near|from)\s+{re.escape(lower_city)}\b", text_lower):
            return canonical
    return None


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
        target_city = _extract_city_from_text(user_lower) or _parse_profile_city_from_system(system_instruction)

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
                "Eligible cancellations trigger a simulated local full refund (no real bank transfer)."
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
                    if target_city:
                        args["city"] = target_city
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
        explicit_add = _is_explicit_add_intent(user_text)

        def _build_search_args(*, offset: int = 0) -> dict[str, Any]:
            args: dict[str, Any] = {"limit": 50, "only_open": True}
            if offset > 0:
                args["offset"] = offset
            if target_city:
                args["city"] = target_city
            if named_match:
                args["query"] = named_match.group(1).strip()
            elif requested_cuisine:
                # Use exact dataset `cuisine` filter rather than `query` so unrelated
                # restaurants with misleading name keywords (e.g. R031 Desserts) do not match.
                args["cuisine"] = requested_cuisine
            return args

        if "search_restaurants" not in prior_tool_names and "search_restaurants" in available_tools:
            return self._make_response(
                tool_calls=(
                    ToolCall(id=self._next_call_id(), name="search_restaurants", arguments=_build_search_args()),
                )
            )

        # 6. Inspect all search_restaurants outputs in this turn (strictly treated as untrusted data).
        search_msgs = [m for m in turn_tools if m.tool_name == "search_restaurants"]
        raw_restaurants: list[dict[str, Any]] = []
        seen_rest_ids: set[str] = set()
        last_search_payload: dict[str, Any] = {}
        for sm in search_msgs:
            payload = _unwrap_tool_payload(sm.content)
            if isinstance(payload, dict):
                last_search_payload = payload
                page_items = payload.get("items")
                if isinstance(page_items, list):
                    for r in page_items:
                        if not isinstance(r, dict):
                            continue
                        rid = r.get("id")
                        if isinstance(rid, str) and rid and rid not in seen_rest_ids:
                            seen_rest_ids.add(rid)
                            raw_restaurants.append(r)

        city_suffix = f" in {target_city}" if target_city else ""
        if not raw_restaurants:
            target = named_match.group(1).strip() if named_match else (requested_cuisine or "your request")
            return self._make_response(
                f"I could not find any open matching restaurants for {target}{city_suffix}. "
                "Nothing was added to your cart. Would you like to try a different cuisine or restaurant?"
            )

        # Guard against restaurants from an unrelated city when the caller's city is known.
        valid_restaurants = list(raw_restaurants)
        if target_city:
            city_matches = [
                r
                for r in valid_restaurants
                if not r.get("city") or str(r.get("city", "")).strip().lower() == target_city.lower()
            ]
            if not city_matches:
                target = named_match.group(1).strip() if named_match else (requested_cuisine or "your request")
                return self._make_response(
                    f"I could not find any open matching restaurants for {target} in {target_city}. "
                    "Nothing was added to your cart. Would you like to try a different cuisine or restaurant?"
                )
            valid_restaurants = city_matches

        if not valid_restaurants:
            return self._make_response("Received an invalid restaurant record. Please try another search.")

        dish_terms = _extract_dish_terms(user_lower) if explicit_add else None
        if explicit_add and not dish_terms:
            return self._make_response(
                "Could you clarify which specific dish you would like to add to your cart? "
                "Nothing was added to your cart."
            )

        # 7. Check eligible open restaurants until a match, ambiguity, or exhaustion.
        # Backend & MCP `get_menu` support limit=1..100 (default 50; max 25 dishes/restaurant).
        menus_by_rid = _collect_menu_results_by_restaurant(messages[latest_user_idx + 1 :], valid_restaurants)
        matched_restaurant: dict[str, Any] | None = None
        matched_dish: dict[str, Any] | None = None
        next_unchecked: dict[str, Any] | None = None

        for candidate_rest in valid_restaurants:
            rest_id = candidate_rest.get("id")
            if not isinstance(rest_id, str) or not rest_id:
                continue
            if rest_id not in menus_by_rid:
                if next_unchecked is None:
                    next_unchecked = candidate_rest
                continue

            menu_payload = menus_by_rid[rest_id]
            dishes = menu_payload.get("items") if isinstance(menu_payload, dict) else None
            valid_dishes = [d for d in dishes if isinstance(d, dict)] if isinstance(dishes, list) else []
            if not valid_dishes:
                continue

            # 8. Correction #2: NEVER call add_to_cart unless user explicitly requested adding/ordering.
            if not explicit_add:
                sample_names = ", ".join(
                    f"{d.get('name')} (INR {d.get('price')})" for d in valid_dishes[:3]
                )
                return self._make_response(
                    f"Here are safe options from {candidate_rest.get('name', rest_id)}: "
                    f"{sample_names}. Let me know which item and quantity you would like me to add to your cart."
                )

            # Strict dish matching — NEVER fall back to valid_dishes[0]!
            assert dish_terms is not None
            cand_dish, ambiguous_options = _match_requested_dish(valid_dishes, dish_terms)
            if ambiguous_options:
                options_text = ", ".join(ambiguous_options[:5])
                return self._make_response(
                    f"Multiple dishes matched '{dish_terms}' at {candidate_rest.get('name', rest_id)}: "
                    f"{options_text}. Could you clarify which specific variant you would like to add? "
                    "Nothing was added to your cart."
                )
            if cand_dish is not None:
                matched_restaurant = candidate_rest
                matched_dish = cand_dish
                break

        if matched_dish is None or matched_restaurant is None:
            if next_unchecked is not None and "get_menu" in available_tools:
                next_rid = next_unchecked.get("id")
                if not isinstance(next_rid, str) or not next_rid:
                    return self._make_response("No valid restaurant ID was returned. Please try another search.")
                menu_args: dict[str, Any] = {
                    "restaurant_id": next_rid,
                    "apply_profile_filters": True,
                    "limit": 50,
                }
                if requested_budget is not None:
                    menu_args["max_price"] = requested_budget
                if "spicy" in user_lower:
                    menu_args["min_spice"] = 3
                return self._make_response(
                    tool_calls=(ToolCall(id=self._next_call_id(), name="get_menu", arguments=menu_args),)
                )

            # Handle restaurant-search pagination when has_more=True and progress is possible.
            if last_search_payload.get("has_more") is True and "search_restaurants" in available_tools:
                prev_offset = last_search_payload.get("offset", 0)
                prev_items = last_search_payload.get("items")
                if isinstance(prev_offset, int) and isinstance(prev_items, list) and prev_items:
                    next_offset = prev_offset + len(prev_items)
                    if next_offset > prev_offset:
                        return self._make_response(
                            tool_calls=(
                                ToolCall(
                                    id=self._next_call_id(),
                                    name="search_restaurants",
                                    arguments=_build_search_args(offset=next_offset),
                                ),
                            )
                        )

            checked_count = len(menus_by_rid)
            if not explicit_add:
                if checked_count == 1:
                    only_rest = valid_restaurants[0]
                    return self._make_response(
                        f"I found {only_rest.get('name', only_rest.get('id'))}, but no dishes matched your "
                        "dietary, allergen, or budget constraints. Nothing was added to your cart."
                    )
                return self._make_response(
                    f"I checked {checked_count} open restaurant(s){city_suffix}, but no dishes matched your "
                    "dietary, allergen, or budget constraints. Nothing was added to your cart."
                )

            return self._make_response(
                f"I could not find '{dish_terms}' on the menu at any of the {checked_count} checked "
                f"open restaurant(s){city_suffix}. Nothing was added to your cart. "
                "Would you like to see available alternatives instead?"
            )

        restaurant_id = str(matched_restaurant.get("id", ""))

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
