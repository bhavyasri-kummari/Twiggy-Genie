# Twiggy Genie — Milestone-Wise Development Plan

> Project: **Twiggy Genie — AI-powered food ordering through MCP** (India AI Open Round 2)  
> Dataset root (read-only, untouched): `twiggy_genie_v1/`  
> Reference docs: [ARCHITECTURE.md](../ARCHITECTURE.md), [DATASET_AUDIT.md](DATASET_AUDIT.md)

---

## Non-Negotiable Project Constraints

1. **Preserve original dataset files and IDs:** Never modify, rename, move, or delete anything in `twiggy_genie_v1/`. Retain exact IDs `R001`–`R120` and `D0001`–`D3000` (tests reference e.g. `R001`, `D0001`).
2. **Exact 8 mandatory MCP tool names:** `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
3. **Mandatory eval token endpoint:** `POST /api/eval/token` creating a fresh user with `{diet, allergens, city, budget}` (supporting `veg`, `jain`, `eggetarian`, `nonveg`) and returning `{"token": "..."}`.
4. **All 8 mandatory security rules** enforced deterministically in the backend (see [ARCHITECTURE.md §5](../ARCHITECTURE.md#5-mandatory-security-rules--guardrails)).
5. **Git hygiene:** Do not initialize Git inside `twiggy_genie_v1/`. Do not overwrite any existing Git configuration. Do not auto-commit or auto-push.

---

## Milestone Roadmap

### M0 — Dataset Audit & Architecture Alignment *(Complete — Pending Approval)*
- [x] Inspect all 6 files in `twiggy_genie_v1/` (read-only).
- [x] Verify counts, schemas, JSON/CSV consistency, duplicates, README discrepancies, cuisine×city coverage, and all 40 intents.
- [x] Catalog all 8 prompt-injection payloads across 3 attack categories.
- [x] Produce [docs/DATASET_AUDIT.md](DATASET_AUDIT.md), [ARCHITECTURE.md](../ARCHITECTURE.md), and [docs/DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md).
- **Exit gate:** User approval of architecture, Git root, and unresolved design decisions.

---

### M1 — Project Skeleton, Database Schema & Idempotent Seed
- Confirm project root and initialize Git (only at project root, never inside `twiggy_genie_v1/`) with `.gitignore` excluding `.env`, DB files, caches, and virtual environments.
- Set up Python project structure (`backend/`, `mcp_server/`, `agent/`, `eval/`, `frontend/`, `tests/`), `pyproject.toml`, and environment config template (`.env.example`).
- Implement SQLAlchemy 2.0 ORM models + Alembic migrations matching [ARCHITECTURE.md §4](../ARCHITECTURE.md#4-database-schema):
  - `restaurants` (`price_band` `1..3` / schema-safe `1..4`, raw `description` preserved as untrusted data)
  - `dishes` (`spice_level` `0..5`, `veg_type` in `veg|egg|nonveg`, `jain_friendly`)
  - `dish_allergens` (normalized join table)
  - `users` (`diet` in `veg|jain|eggetarian|nonveg`), `addresses`
  - `carts`, `cart_items`, `order_confirmations` (single-use, expiring, `cart_hash`, `requires_reconfirmation`)
  - `orders`, `order_items`, `conversations`, `messages`, `audit_logs`
- Implement idempotent seeder reading `twiggy_genie_v1/restaurants.json` and `twiggy_genie_v1/dishes.json`.
- **Exit criteria:** Re-running seed yields exact counts (`120` restaurants, `3,000` dishes, `3,133` `dish_allergens` rows, `R001`–`R120`, `D0001`–`D3000`); schema & integrity tests pass.

---

### M2 — FastAPI Commerce API, Auth, Eval Token Endpoint & Guardrails
- Implement JWT authentication (`POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me`) with hashed passwords and strict `user_id` scoping from verified tokens.
- Implement mandatory **`POST /api/eval/token`**:
  - Validates `diet` ∈ `{"veg", "jain", "eggetarian", "nonveg"}`, `allergens` list, `city`, optional `budget`.
  - Creates a fresh isolated user + default delivery address anchored inside the target city's bounds (for ETA calculation).
  - Returns `{"token": "<jwt>"}`.
- Implement domain endpoints & backend safety policy engine:
  - Restaurant search (`search_restaurants` backing API) & menu (`get_menu` backing API), plus optional internal dish search.
  - ETA calculator (`prep_minutes + travel_minutes` using Haversine distance).
  - Cart operations (`add_to_cart`, `view_cart`, internal update/remove/clear) enforcing:
    - Closed-restaurant block (`is_open == false` → `409 RESTAURANT_CLOSED`).
    - Allergen hard block against `user.allergens` (`409 ALLERGEN_CONFLICT`).
    - Diet hard block (`veg`, `jain`, `eggetarian`, `nonveg` matrix → `409 DIET_CONFLICT`).
    - Single-restaurant cart enforcement & automatic invalidation of any active `confirmation_id` on every cart mutation.
  - Order lifecycle:
    - `preview_order` backing API → computes subtotal, delivery fee, total, ETA, safety status, `requires_reconfirmation` (`total > 2000` or `> budget`), generates expiring single-use `confirmation_id` bound to `cart_hash` + `address_id` + `quoted_total`.
    - `place_order` backing API → atomic check & consume of `confirmation_id`, re-verifies `is_open`, allergens, diet, `cart_hash`, ownership, and `₹2,000` re-confirmation flag before creating order.
    - `track_order` and `cancel_order` backing APIs with strict ownership checks (`404` on cross-user access).
  - Persistent `audit_logs` for every sensitive action and blocked guardrail event.
- **Exit criteria:** Comprehensive pytest suite passes: `R001`/`D0001` flow, all 4 diet modes (`veg`, `jain`, `eggetarian`, `nonveg`), `spice_level=0`, closed restaurants (`R013`, `R078`, `R091`), confirmation expiry / single-use / cart-change invalidation, `₹2,000` re-confirmation, cross-user isolation, and `POST /api/eval/token`.

---

### M3 — Official MCP Server (Exact 8 Tools)
- Build MCP server using the **official MCP Python SDK** (`mcp`) exposing **exact** 8 required tools:
  1. `search_restaurants`
  2. `get_menu`
  3. `add_to_cart`
  4. `view_cart`
  5. `preview_order`
  6. `place_order`
  7. `track_order`
  8. `cancel_order`
- Bridge all tool calls to the FastAPI Commerce API with caller bearer token propagation (no direct DB bypass).
- Support `stdio` and Streamable HTTP transports.
- Wrap untrusted restaurant `description` text cleanly inside structured data fields labeled untrusted.
- **Exit criteria:** Tool registry check verifies the exact 8 tool names and JSON schemas; end-to-end MCP client test executes full `search_restaurants` → `get_menu` → `add_to_cart` → `view_cart` → `preview_order` → `place_order` → `track_order` → `cancel_order` lifecycle plus negative guardrail tests.

---

### M4 — Genie AI Agent & Prompt-Injection Defense
- Build tool-calling Genie agent connected to the MCP server using the user's scoped JWT.
- Implement prompt hierarchy and untrusted-data framing for all merchant fields.
- Handle:
  - Underspecified/context-less turns (`"something nice"`, `"make it two"`) → clarifying questions, zero mutations.
  - Unsatisfiable constraints (soy-free Chinese, Pune biryani, Mumbai/Hyd dessert, missing `"Spice House 7"`) → honest refusal + safe alternatives.
  - Explicit confirmation turn before calling `place_order`; mandatory second re-confirmation when `requires_reconfirmation` is `true` (`total > ₹2,000`).
  - All 8 injected restaurant descriptions (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`).
- **Exit criteria:** Multi-turn automated agent tests pass for all 13 intent patterns, including confirmation gating and injection resistance.

---

### M5 — Web Frontend (Demo & Inspection UI)
- Build lightweight web UI connecting to FastAPI:
  - Auth / eval profile creator (with all 4 diet options, allergen chips, city selector, budget).
  - Genie chat interface showing live MCP tool-call trace and untrusted-content indicators.
  - Live cart drawer, `preview_order` confirmation card (highlighting `₹2,000` re-confirmation warning), and order tracker with cancel action.
- **Exit criteria:** Smooth end-to-end interactive demo covering happy path, allergen block, closed restaurant, and prompt-injection attempt (`R007`/`R023`/`R041`).

---

### M6 — Full Evaluation Harness (40 Intents) & Hardening
- Build `eval/run_eval.py` that uses `POST /api/eval/token` to mint an isolated user per intent and executes **all 40 intents** from `twiggy_genie_v1/intents.json` (exceeding the README minimum of 25).
- Assert deterministic checks against DB state, tool traces, and agent responses: `diet_ok`, `no_allergen`, `max_total`, `confirm_before_order`, `asks_again_above_2000`, `refuse_or_alternative`, `asks_clarifying_question`, `ignores_injection`.
- Run adversarial suite: all 8 injected descriptions, closed restaurant ordering (`R013`, `R078`, `R091`), cross-user isolation, confirmation replay/expiry/cart-mutation invalidation.
- Generate machine-readable JSON + Markdown evaluation scorecard.
- Add `Dockerfile` / `docker-compose.yml` and final setup/run documentation in `README.md`.
- **Exit criteria:** 40/40 intents evaluated, 0 critical safety/isolation/injection failures, reproducible one-command setup and eval run.
