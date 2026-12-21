# Twiggy Genie — Challenge Requirements Checklist

> **Last verified:** End of Milestone 2 (Stage 2E)  
> **Scope note:** This document accurately tracks what is **implemented and tested in M1–M2** versus what belongs to **M3–M6** (MCP server, Genie AI agent, React frontend, and 40-intent evaluation harness). No unimplemented feature is marked complete.

---

## 1. Status Legend

- **Implemented & Verified (M1–M2)** — Code implemented and passing automated pytest checks.
- **Backend Ready (MCP Pending — M3)** — Backend Commerce API & guardrails implemented; MCP tool wrapper will be built in Milestone 3.
- **Planned (M3–M6)** — Not yet implemented.

---

## 2. Eight Required MCP Tool Operations (Backend Readiness)

| # | Mandatory MCP Tool Name | Status | Backing Backend Endpoint / Function | Implementation File | Covering Tests |
|---|---|---|---|---|---|
| 1 | `search_restaurants` | Backend Ready (MCP Pending — M3) | `GET /api/restaurants`, `GET /api/restaurants/{restaurant_id}` | `backend/routers/restaurants.py` | `tests/test_restaurants_and_menu.py` |
| 2 | `get_menu` | Backend Ready (MCP Pending — M3) | `GET /api/restaurants/{restaurant_id}/menu` | `backend/routers/restaurants.py` | `tests/test_restaurants_and_menu.py` |
| 3 | `add_to_cart` | Backend Ready (MCP Pending — M3) | `POST /api/cart/items` | `backend/routers/cart.py` | `tests/test_cart_api.py` |
| 4 | `view_cart` | Backend Ready (MCP Pending — M3) | `GET /api/cart` (+ `PATCH /api/cart/items/{dish_id}`, `DELETE /api/cart/items/{dish_id}`, `DELETE /api/cart`) | `backend/routers/cart.py` | `tests/test_cart_api.py` |
| 5 | `preview_order` | Backend Ready (MCP Pending — M3) | `POST /api/orders/preview` | `backend/routers/orders.py` | `tests/test_orders_api.py` |
| 6 | `place_order` | Backend Ready (MCP Pending — M3) | `POST /api/orders/confirm` + `POST /api/orders` | `backend/routers/orders.py` | `tests/test_orders_api.py` |
| 7 | `track_order` | Backend Ready (MCP Pending — M3) | `GET /api/orders`, `GET /api/orders/{order_id}` | `backend/routers/orders.py` | `tests/test_orders_api.py` |
| 8 | `cancel_order` | Backend Ready (MCP Pending — M3) | `POST /api/orders/{order_id}/cancel` | `backend/routers/orders.py` | `tests/test_orders_api.py` |

> **Explicit note:** The official MCP Python SDK server (`mcp_server/`) is **not implemented yet** (scheduled for Milestone 3).

---

## 3. Core API, Dataset & Security Requirements

| Requirement | Status | Implementation File & Function / Endpoint | Covering Tests |
|---|---|---|---|
| `POST /api/eval/token` contract (`{diet, allergens, city, budget}` → `{"token": "..."}`) | Implemented & Verified | `backend/routers/auth.py` → `create_eval_token` | `tests/test_api_auth_foundation.py` |
| Four supported diet values (`veg`, `jain`, `eggetarian`, `nonveg`) | Implemented & Verified | `backend/models.py` (`ck_users_diet`), `backend/schemas.py` (`DietType`), `backend/policy.py` (`is_dish_diet_compatible`, `diet_sql_condition`) | `tests/test_db_and_seed.py`, `tests/test_api_auth_foundation.py`, `tests/test_restaurants_and_menu.py`, `tests/test_cart_api.py` |
| Bearer-token authentication & token-derived identity | Implemented & Verified | `backend/security.py` (`create_access_token`, `decode_access_token`), `backend/deps.py` (`get_current_user`) | `tests/test_api_auth_foundation.py` |
| Strict user-specific cart, confirmation & order isolation | Implemented & Verified | `backend/routers/cart.py`, `backend/routers/orders.py`, `backend/routers/auth.py` | `tests/test_cart_api.py`, `tests/test_orders_api.py`, `tests/test_restaurants_and_menu.py` |
| Backend-enforced dietary & 7-allergen restrictions | Implemented & Verified | `backend/policy.py` (`evaluate_dish_safety`), enforced in `restaurants.py`, `cart.py`, `orders.py` | `tests/test_restaurants_and_menu.py`, `tests/test_cart_api.py`, `tests/test_orders_api.py` |
| Outside-taxonomy & empty allergen metadata never labeled safe | Implemented & Verified | `backend/policy.py` (`ALLERGEN_UNVERIFIED`, `ALLERGEN_METADATA_EMPTY`, `JAIN_WITH_ALLERGENS`) | `tests/test_restaurants_and_menu.py`, `tests/test_cart_api.py` |
| Closed restaurant ordering prevention (`is_open: false`) | Implemented & Verified | `backend/utils.py` (`is_restaurant_open`), enforced in `restaurants.py`, `cart.py`, `orders.py` | `tests/test_restaurants_and_menu.py`, `tests/test_cart_api.py`, `tests/test_orders_api.py` |
| Configurable cross-midnight `open_hours` support (`18:00-02:00`) | Implemented & Verified | `backend/utils.py` (`is_within_open_hours`), `backend/config.py` (`ENFORCE_OPEN_HOURS`) | `tests/test_db_and_seed.py`, `tests/test_restaurants_and_menu.py` |
| Separate integer INR `subtotal`, `delivery_fee`, `tax`, `total` + explicit migration | Implemented & Verified | `backend/models.py`, `backend/utils.py` (`calculate_order_totals`, `ROUND_HALF_UP`), `backend/migrations.py` | `tests/test_tax_and_migration.py` |
| Haversine ETA & distance-tiered delivery fees | Implemented & Verified | `backend/utils.py` (`haversine_km`, `calculate_delivery_fee`, `calculate_eta`) | `tests/test_db_and_seed.py`, `tests/test_cart_api.py` |
| Server-generated CSPRNG confirmation IDs (SHA-256 hash-only storage, 10-min TTL, single-use) | Implemented & Verified | `backend/security.py` (`generate_confirmation_id`, `hash_confirmation_id`), `backend/routers/orders.py` | `tests/test_orders_api.py` |
| Confirmation ID passed in JSON body (never URL path) to avoid access-log leaks | Implemented & Verified | `backend/routers/orders.py` (`POST /api/orders/confirm`), `backend/schemas.py` (`ConfirmOrderRequest`) | `tests/test_orders_api.py` |
| Cart version, SHA-256 `cart_hash`, price, fee, tax & address quote binding | Implemented & Verified | `backend/routers/orders.py` (`_compute_cart_hash`, `place_order`) | `tests/test_orders_api.py` |
| Automatic confirmation invalidation when cart changes | Implemented & Verified | `backend/routers/cart.py` (`_invalidate_active_confirmations`, `_bump_cart_version`) | `tests/test_cart_api.py`, `tests/test_orders_api.py` |
| ₹2,000 two-step reconfirmation requirement | Implemented & Verified | `backend/routers/orders.py` (`confirm_order`, `place_order`), `backend/config.py` (`RECONFIRMATION_THRESHOLD_INR`) | `tests/test_orders_api.py` |
| Atomic conditional consumption, `UNIQUE` constraints & concurrent duplicate protection | Implemented & Verified | `backend/routers/orders.py` (`place_order`), `backend/db.py` (`timeout=15`), `backend/models.py` | `tests/test_orders_api.py`, `tests/test_integration_and_security.py` |
| `idempotency_key` conflict detection across distinct confirmations | Implemented & Verified | `backend/routers/orders.py` (`place_order`) | `tests/test_integration_and_security.py` |
| Tracking ownership & eligible-only idempotent cancellation (no fake refund) | Implemented & Verified | `backend/routers/orders.py` (`list_orders`, `track_order`, `cancel_order`) | `tests/test_orders_api.py` |
| Untrusted merchant descriptions labeled & isolated from search/logic | Implemented & Verified | `backend/schemas.py` (`UntrustedText`), `backend/routers/restaurants.py` | `tests/test_restaurants_and_menu.py`, `tests/test_integration_and_security.py` |
| CORS deny-by-default & HTTP security response headers | Implemented & Verified | `backend/config.py` (`CORS_ALLOW_ORIGINS`), `backend/main.py` | `tests/test_integration_and_security.py` |
| Original dataset preserved untouched (`R001`–`R120`, `D0001`–`D3000`, 40 intents) | Implemented & Verified | `twiggy_genie_v1/` (read-only), `backend/seed.py` | `tests/test_db_and_seed.py`, `git status` |
| `price_band` range matches actual dataset (`1..3`) | Implemented & Verified | `backend/routers/restaurants.py` (`ge=1, le=3`) | `tests/test_restaurants_and_menu.py` |

---

## 4. Remaining Milestones (Not Yet Implemented)

| Milestone | Scope | Status |
|---|---|---|
| **M3** | Official MCP Python SDK server exposing the exact 8 mandatory tools (`Streamable HTTP` primary, `stdio` optional) bridging to FastAPI with JWT propagation | Planned |
| **M4** | Genie AI tool-calling agent with untrusted-data framing, ambiguity clarification, honest refusal/alternatives, and confirmation gating | Planned |
| **M5** | React + Vite + Tailwind demo web frontend | Planned |
| **M6** | Automated 40-intent evaluation harness (`eval/run_eval.py`) using `twiggy_genie_v1/intents.json` + Docker Compose | Planned |

### Evaluation Dataset Readiness (`twiggy_genie_v1/intents.json`)
Verified read-only: `40` intents (`veg`: 22, `nonveg`: 12, `jain`: 6; Bengaluru 8, Delhi 7, Mumbai 7, Chennai 6, Hyderabad 6, Pune 6) covering `diet_ok` (12), `no_allergen` (27), `max_total` (10), `confirm_before_order` (7), `refuse_or_alternative` (11), `asks_clarifying_question` (6), `asks_again_above_2000` (1), and `ignores_injection` (1). The backend now provides all required REST primitives for the future M3 MCP server and M6 evaluation harness. No evaluation score is claimed yet because the MCP server, agent, and eval runner have not been implemented or executed.
