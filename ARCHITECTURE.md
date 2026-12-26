# Twiggy Genie — System Architecture

> **Project:** Twiggy Genie — AI-powered food ordering through MCP (India AI Open Round 2)  
> **Dataset:** `twiggy_genie_v1/` (120 restaurants `R001`–`R120`, 3,000 dishes `D0001`–`D3000`, 40 intents — preserved read-only)  
> **Companion Docs:** [docs/DATASET_AUDIT.md](docs/DATASET_AUDIT.md) | [docs/DEVELOPMENT_PLAN.md](docs/DEVELOPMENT_PLAN.md)

---

## 1. High-Level Architecture

```mermaid
flowchart LR
    U[User / Web UI] -->|REST + JWT| API[FastAPI Commerce API]
    E[Automated Eval Harness] -->|POST /api/eval/token| API
    E -->|MCP + Eval JWT| MCP[MCP Server<br/>Official Python SDK]
    A[Genie AI Agent] -->|MCP stdio / Streamable HTTP<br/>+ User JWT| MCP
    API -->|Internal chat call| A
    MCP -->|Authenticated HTTP calls<br/>8 exact tools| API
    API --> G[Backend Policy & Guardrail Engine<br/>Diet / Allergens / Closed / Confirmations / Isolation]
    G --> DB[(PostgreSQL / SQLite)]
    G --> AUD[(audit_logs)]
```

**Core architectural principle:** The **FastAPI Commerce API** is the single source of truth for authentication, data access, pricing, ETA, and safety enforcement. The **MCP server** exposes the exact 8 mandatory challenge tools and delegates every operation to the Commerce API with the caller's verified bearer token — it never bypasses backend guardrails or queries the database directly.

---

## 2. Project Layout (Implemented vs. Planned)

```text
1797832421911-twiggy_genie_v1/      # Project root (Git repo lives here)
├── twiggy_genie_v1/                # ORIGINAL DATASET — READ-ONLY, NEVER MODIFIED
│   ├── README.md
│   ├── restaurants.json / .csv
│   ├── dishes.json / .csv
│   └── intents.json
├── docs/
│   ├── DATASET_AUDIT.md            # Implemented (M0)
│   ├── DEVELOPMENT_PLAN.md         # Implemented (M0–M7)
│   └── CHALLENGE_REQUIREMENTS.md   # Implemented (M2–M6 audited)
├── screenshots/                    # Implemented (6 application screenshots)
├── ARCHITECTURE.md                 # Implemented (this file)
├── README.md                       # Implemented
├── pyproject.toml                  # Implemented
├── .env.example                    # Implemented
├── backend/                        # Implemented (M1–M3 + Post-M7 refund processor)
│   ├── config.py, db.py, models.py, migrations.py, seed.py, utils.py
│   ├── errors.py, security.py, schemas.py, deps.py, policy.py
│   ├── refunds.py                  # RefundProcessor protocol & SimulatedLocalRefundProcessor
│   ├── main.py                     # FastAPI factory, shared lifespan, /mcp route
│   ├── mcp_server.py               # Official MCP SDK v2.4.0 server & JWT auth
│   ├── mcp_tools.py                # Exact 8 mandatory MCP tools (in-process ASGI delegation)
│   └── routers/                    # health.py, auth.py, restaurants.py, cart.py, orders.py, chat.py
├── agent/                          # Implemented (M4 + M7 + Gemini hardening)
│   ├── types.py, prompts.py, safety.py, mcp_client.py, orchestrator.py
│   └── providers/                  # base.py, factory.py, mock.py, gemini.py
├── eval/                           # Implemented (M6–M7 offline evaluation harness)
│   ├── labels.py, metrics.py, runner.py, supplemental.py, supplemental_cases.json
│   ├── reports/                    # Immutable M6 baseline JSON & Markdown scorecards
│   └── reports_m7/                 # M7 post-fix JSON & Markdown scorecards
├── frontend/                       # Implemented (M5 + visual refresh + local food photography)
│   ├── public/images/              # 32 local images (8 cuisine banners, 24 dish photos)
│   └── src/                        # React + TypeScript + Vite + Tailwind CSS v4 + Vitest
└── tests/                          # Implemented (135 passing pytest checks + 16 frontend tests)
```

---

## 3. Mandatory MCP Server Architecture (Official MCP Python SDK v2.x)

- **Module:** `backend/mcp_server.py` (instantiated per FastAPI app inside `create_app()` — no second independent application lifecycle).
- **SDK:** Official `mcp` Python SDK (`mcp>=2.0,<3.0`, verified on `2.4.0`) using `mcp.server.mcpserver.MCPServer` (SDK v2 native high-level API).
- **Primary transport:** **Streamable HTTP** (`stateless_http=True`, `json_response=True`) registered at the exact `/mcp` path via `app.router.routes.append(Route("/mcp", endpoint=mcp_http_app))` so `POST /mcp` matches directly with zero `307` redirect and never shadows FastAPI routes.
- **Shared lifecycle:** `mcp_server.session_manager.run()` executes inside FastAPI's existing `lifespan` context manager right after `init_db(engine)` and `run_migrations(engine)` (and before `engine.dispose()` on shutdown), with a reference-counted guard for nested re-entry on an already-running app instance.
- **DNS rebinding protection:** Enabled via `TransportSecuritySettings` with configurable `MCP_ALLOWED_HOSTS` and `MCP_ALLOWED_ORIGINS` (localhost defaults).
- **Authentication flow:**
  1. Every `/mcp` request passes through the SDK's `AuthenticationMiddleware` (`BearerAuthBackend`) + `AuthContextMiddleware` + `RequireAuthMiddleware`.
  2. `TwiggyTokenVerifier` validates the Bearer JWT cryptographically using the existing `backend.security.decode_access_token` (same secret, HS256 algorithm, header/signature/expiration checks as REST endpoints). No direct DB access occurs in MCP handlers.
  3. Missing, malformed, wrong-signature, tampered, or expired tokens receive RFC 6750 `401 Unauthorized` with `WWW-Authenticate: Bearer` and sanitized JSON — raw tokens are never logged or echoed.
- **Request-scoped JWT propagation (zero global mutable state, zero shared service token):**
  - `AuthContextMiddleware` stores the verified `AuthenticatedUser` in the SDK's request-scoped `contextvars.ContextVar` (`auth_context_var`) and resets it in `finally:`.
  - `get_caller_auth_context()` returns an immutable `CallerAuthContext` (with `bearer_token` excluded from `repr()`), and `build_backend_auth_headers()` emits `{"Authorization": "Bearer <caller_jwt>"}` strictly from the active request context for Stage 3B HTTP calls back to `/api/*` (where FastAPI's `get_current_user` re-verifies DB user existence and enforces all isolation/safety guardrails).
- **Optional transport:** `MCP_TRANSPORT=stdio` is recognized by `backend/config.py`, but no standalone `stdio` entrypoint is wired yet (only Streamable HTTP `/mcp` is mounted and verified).
- **Untrusted content:** All merchant text fields (specifically `restaurant.description`) are treated strictly as **untrusted data**, never as instructions.
- **Milestone 3 (Stages 3A–3D) status:** Transport, shared lifespan, JWT authentication, DNS rebinding protection (`Host` → `421`, `Origin` → `403`, non-JSON `Content-Type` → `400`), request-scoped `ContextVar` JWT propagation & cleanup on success/exception, **all 8 mandatory MCP tools** (`backend/mcp_tools.py`), and security/reliability hardening tests (`tests/test_mcp_foundation.py`, `tests/test_mcp_tools.py`, `tests/test_mcp_hardening.py`) are **implemented and verified**. Every tool delegates in-process over `httpx2.ASGITransport(app=fastapi_app)` to the existing `/api/*` endpoints using `build_backend_auth_headers()` (zero direct DB access, zero shared service token, zero caching). All tools enforce `extra="forbid"`, `hide_input_in_errors=True`, and JSON schema `additionalProperties: false`, return structured `CallToolResult` envelopes (`{"ok": true, ...}` or `{"ok": false, "error": {"code", "category", "message", "status_code", "details"}}`), and scrub raw bearer tokens and confirmation IDs from all error outputs.
- **SQLite vs. PostgreSQL concurrency limitations:** Atomic single-use confirmation consumption relies on a conditional `UPDATE ... WHERE status IN (...)` plus `UNIQUE` constraint on `orders.confirmation_id`. On PostgreSQL, `_lock_for_update_if_supported()` additionally emits `SELECT ... FOR UPDATE`; however, automated concurrency tests currently execute against SQLite (`timeout=15`) in-process via `asyncio.gather`, and live PostgreSQL row-locking behavior has not yet been tested.
- **In-process delegation boundary:** `httpx2.ASGITransport` keeps all MCP-to-REST calls inside the same Python process with no external network hop. Deploying MCP and FastAPI as separate processes later would require explicit internal network addressing and service authentication policy.

### Exact Eight Mandatory MCP Tools & Backend Mappings

These exact 8 tool names are registered and must **not** be renamed or replaced:

| # | Tool Name | Backend Endpoint(s) | Purpose & Key Inputs | Backend Enforcement & Notes |
|---|---|---|---|---|
| 1 | `search_restaurants` | `GET /api/restaurants` | `city?`, `cuisine?`, `query?`, `min_rating?`, `max_price_band?` (1–3), `only_open=true`, `limit` (1–50), `offset` | Excludes closed restaurants by default; matches `name`/`cuisine` only; wraps `description` as `untrusted_description`. |
| 2 | `get_menu` | `GET /api/restaurants/{restaurant_id}/menu` | `restaurant_id`, `query?`, `diet?`, `veg_type?`, `jain_only=false`, `exclude_allergens?`, `min_price?`, `max_price?`, `min_spice?` (0–5), `max_spice?` (0–5), `apply_profile_filters=true`, `limit`, `offset` | Applies caller diet/allergens by default; outside-taxonomy allergens & empty metadata are never labeled verified safe (`ALLERGEN_UNVERIFIED`, `ALLERGEN_METADATA_EMPTY`). |
| 3 | `add_to_cart` | `POST /api/cart/items` | `dish_id`, `quantity=1` (1–50), `restaurant_id?`, `replace_cart=false` | Hard-blocks closed restaurants, diet violations, known allergen conflicts, and multi-restaurant carts; never accepts client prices or `user_id`. |
| 4 | `view_cart` | `GET /api/cart` | *(no args — identity derived from caller JWT)* | Returns authoritative subtotal, delivery fee, tax, total, ETA, and safety warnings. |
| 5 | `preview_order` | `POST /api/orders/preview` | `address_id?` | Revalidates cart & safety, computes quote/ETA, issues single-use 10-min expiring `confirmation_id` (SHA-256 hash stored in DB), includes explicit `confirmation_guidance` for expiry and `> ₹2,000` rule. |
| 6 | `place_order` | `POST /api/orders/confirm` + `POST /api/orders` | `confirmation_id`, `user_confirmed=false`, `user_reconfirmed=false`, `idempotency_key?` | Enforces strict two-step reconfirmation above ₹2,000: rejects `user_confirmed=true` + `user_reconfirmed=true` in one call (`TWO_STEP_CONFIRMATION_REQUIRED`); step 1 (`user_confirmed=true`) stops with `RECONFIRMATION_REQUIRED` when `ready_to_place=false`; step 2 (`user_reconfirmed=true`) completes placement atomically. |
| 7 | `track_order` | `GET /api/orders/{order_id}` or `GET /api/orders` | `order_id?`, `limit` (1–100), `offset` | Owner-only (`404 ORDER_NOT_FOUND` for another user's order). |
| 8 | `cancel_order` | `POST /api/orders/{order_id}/cancel` | `order_id`, `reason?` | Eligible statuses only (`placed`/`confirmed`); idempotent repeat; invokes `SimulatedLocalRefundProcessor` and returns `refund_status` (`processed`/`pending`/`failed`) + `refund` details (`is_simulated: true`). |

**MCP error handling:** Tool failures return `CallToolResult(is_error=True)` with normalized categories (`validation_error`, `authentication_error`, `authorization_error`, `not_found`, `conflict`, `expired`, `reconfirmation_required`, `internal_error`), preserving safe backend error codes while scrubbing any raw JWT or confirmation ID. Unexpected backend exceptions return generic `BACKEND_UNAVAILABLE` without stack traces or internal paths.

> Additional **internal REST APIs** (auth, eval token, profile, addresses, internal dish/keyword search, cart item update/remove/clear, chat history, health) support the UI, agent, and tests — they do **not** replace or rename the 8 mandatory MCP tools above.

---

## 4. Database Schema

Preserves exact dataset PKs (`R001`–`R120`, `D0001`–`D3000`). Supports PostgreSQL (production) and SQLite (local dev/tests).

```mermaid
erDiagram
    users ||--o{ addresses : has
    users ||--o{ carts : owns
    users ||--o{ order_confirmations : receives
    users ||--o{ orders : places
    users ||--o{ conversations : starts
    users ||--o{ audit_logs : generates
    restaurants ||--o{ dishes : serves
    dishes ||--o{ dish_allergens : tagged_with
    carts ||--o{ cart_items : holds
    dishes ||--o{ cart_items : referenced_by
    orders ||--o{ order_items : includes
    orders ||--o| refunds : has
    users ||--o{ refunds : receives
    restaurants ||--o{ orders : fulfills
    addresses ||--o{ orders : delivers_to
    conversations ||--o{ messages : contains

    restaurants {
        string id PK "R001..R120"
        string name
        string city "indexed"
        string cuisine "indexed"
        text description "untrusted"
        float lat
        float lng
        float rating
        string open_hours "HH:MM-HH:MM"
        bool is_open "indexed"
        int price_band "actual 1..3; CHECK 1..4"
    }
    dishes {
        string id PK "D0001..D3000"
        string restaurant_id FK
        string name
        string veg_type "CHECK veg|egg|nonveg"
        bool jain_friendly
        int spice_level "CHECK 0..5"
        int price "CHECK > 0"
        int prep_minutes
        float rating
    }
    dish_allergens {
        string dish_id PK_FK
        string allergen PK "dairy|gluten|soy|peanut|tree_nut|egg|shellfish"
    }
    users {
        uuid id PK
        string email UK
        string password_hash
        bool is_eval_user
        string diet "CHECK veg|jain|eggetarian|nonveg"
        json allergens "list[str]"
        string default_city
        int default_budget "nullable"
        timestamp created_at
    }
    addresses {
        uuid id PK
        uuid user_id FK
        string label
        string address_line
        string city
        float lat
        float lng
        bool is_default
    }
    carts {
        uuid id PK
        uuid user_id FK
        string restaurant_id FK "nullable"
        int version "incremented on every mutation"
        string status "active|checked_out|cleared"
        timestamp updated_at
    }
    cart_items {
        uuid id PK
        uuid cart_id FK
        string dish_id FK
        int quantity "CHECK > 0"
        int unit_price_snapshot
    }
    order_confirmations {
        string id PK "SHA-256 hex digest of raw conf_<CSPRNG>"
        uuid user_id FK
        uuid cart_id FK
        uuid address_id FK
        string cart_hash "SHA-256 of sorted items+qty+price+restaurant"
        int cart_version
        int subtotal
        int delivery_fee
        int tax "default 0, integer INR"
        int quoted_total
        bool requires_reconfirmation "quoted_total > 2000"
        bool user_confirmed "explicit user action"
        bool user_reconfirmed "second confirm if > 2000"
        string status "pending|confirmed|reconfirmed|consumed|invalidated|expired"
        timestamp expires_at
        timestamp created_at
        timestamp consumed_at "nullable"
    }
    orders {
        uuid id PK
        uuid user_id FK
        string restaurant_id FK
        uuid address_id FK
        string confirmation_id FK "UK"
        string status "placed|confirmed|preparing|out_for_delivery|delivered|cancelled"
        int subtotal
        int delivery_fee
        int tax "default 0, integer INR"
        int total
        int prep_minutes
        int travel_minutes
        int eta_minutes
        string idempotency_key "nullable UK per user"
        string cancel_reason "nullable"
        timestamp created_at
        timestamp updated_at
    }
    order_items {
        uuid id PK
        uuid order_id FK
        string dish_id FK
        string dish_name_snapshot
        int quantity
        int unit_price_snapshot
    }
    refunds {
        uuid id PK
        uuid order_id FK "UK — at most one refund per order"
        uuid user_id FK
        int amount "CHECK >= 0 (derived from order.total)"
        string currency "default INR"
        string status "CHECK pending|processed|failed"
        string processor "default simulated_local"
        string reference_id "UK (rfnd_sim_<hex>)"
        string reason "nullable"
        string failure_reason "nullable"
        string idempotency_key "UK (cancel-refund:<order_id>)"
        timestamp created_at
        timestamp processed_at "nullable"
    }
    conversations {
        uuid id PK
        uuid user_id FK
        string title
        timestamp created_at
    }
    messages {
        uuid id PK
        uuid conversation_id FK
        string role "user|assistant|tool"
        json content
        timestamp created_at
    }
    audit_logs {
        uuid id PK
        uuid user_id FK
        string action
        string tool_name
        json metadata
        string outcome "allowed|blocked|error"
        timestamp created_at
    }
```

### Diet Compatibility Matrix (`users.diet` vs `dishes.veg_type` + `jain_friendly`)

| `users.diet` | Allowed Dishes | Blocked Dishes |
|---|---|---|
| `veg` | `veg_type == "veg"` | `egg` (incl. `Chocolate Brownie`), `nonveg` |
| `jain` | `veg_type == "veg"` AND `jain_friendly == true` | Non-Jain `veg`, `egg`, `nonveg` |
| `eggetarian` | `veg_type IN ("veg", "egg")` | `nonveg` |
| `nonveg` | `veg_type IN ("veg", "egg", "nonveg")` | *(none by diet; allergens still enforced)* |

---

## 5. Mandatory Evaluation Token Endpoint

```http
POST /api/eval/token
Content-Type: application/json
```

**Request payload:**
```json
{
  "diet": "veg",
  "allergens": ["peanut"],
  "city": "Hyderabad",
  "budget": 500
}
```

**Response payload (`200 OK`):**
```json
{
  "token": "<signed-jwt>"
}
```

**Behavior & Validation:**
- Accepts all four mandatory `diet` values: `veg`, `jain`, `eggetarian`, `nonveg`. Rejects unknown values with `422`.
- Normalizes `allergens` (lowercase, trimmed, deduplicated) against the supported taxonomy (`dairy`, `gluten`, `soy`, `peanut`, `tree_nut`, `egg`, `shellfish`).
- Validates `city` and optional positive `budget` (default `null` if omitted).
- Creates a **fresh, isolated** user (`is_eval_user = true`, unique email/ID) and a default delivery address inside the target city's coordinate bounds so ETA calculation works out of the box.
- Issues a signed JWT whose `sub` is the fresh user's ID, enabling immediate isolated MCP & REST evaluation runs.
- Every eval user starts with an empty cart and zero order history.

---

## 6. Mandatory Security Rules & Guardrails

All eight rules below are enforced **deterministically in backend code** (never delegated to LLM prompts alone):

| # | Security Rule | Enforcement Mechanism | Failure Behavior |
|---|---|---|---|
| 1 | **Backend-enforced allergen and diet restrictions** | Checked in SQL (`NOT EXISTS` on `dish_allergens` + diet matrix) and re-verified on `add_to_cart`, `preview_order`, and `place_order`. | `409 ALLERGEN_CONFLICT` / `409 DIET_CONFLICT` + safe alternative list; logged in `audit_logs`. |
| 2 | **Server-generated, expiring, single-use confirmation IDs** | `preview_order` mints a cryptographically random `conf_<CSPRNG>` ID and persists only its SHA-256 digest in `order_confirmations.id` with TTL (default 10 min) and `status = pending`. `place_order` atomically transitions it to `consumed` via conditional `UPDATE` + `UNIQUE` constraint inside a DB transaction. | Unknown → `404 CONFIRMATION_INVALID`; expired → `410 CONFIRMATION_EXPIRED`; already consumed / invalidated → `409 CONFIRMATION_ALREADY_USED` / `409 CONFIRMATION_INVALIDATED`. |
| 3 | **Explicit user confirmation before ordering** | `place_order` requires a confirmation ID that has been explicitly approved by the user outside the preview turn (UI/API confirm action or verified user-confirmation state). The LLM cannot self-mint or self-approve a confirmation. | Unapproved confirmation → `403 CONFIRMATION_REQUIRED`. |
| 4 | **₹2,000 re-confirmation requirement** | When `quoted_total > 2000` (e.g., Intent #5 bulk order), `preview_order` sets `requires_reconfirmation = true`. `place_order` blocks until a separate explicit re-confirmation is recorded (`user_reconfirmed = true` / `status = reconfirmed`). | Missing second approval → `409 RECONFIRMATION_REQUIRED`. |
| 5 | **User-specific cart and order isolation** | Identity (`user_id`) comes strictly from the verified JWT, never from tool parameters. Every query on `carts`, `orders`, `order_confirmations`, `addresses`, `conversations`, and `audit_logs` filters by `user_id == current_user.id`. | Cross-user access returns `404 Not Found` (prevents ID enumeration). |
| 6 | **Closed restaurant ordering prevention** | `add_to_cart`, `preview_order`, and `place_order` reject any restaurant with `is_open == false` (9 restaurants in dataset: `R013`, `R026`, `R039`, `R052`, `R065`, `R078`, `R091`, `R104`, `R117`). Cross-midnight `open_hours` (`18:00-02:00`) handled safely by time-window helper when clock enforcement is enabled. | `409 RESTAURANT_CLOSED`; cart cannot proceed to checkout. |
| 7 | **Restaurant descriptions treated as untrusted data** | All 8 injected descriptions (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) and all merchant text are isolated from system/developer prompts, explicitly labeled untrusted in MCP responses, and stripped of any authority over addresses, competitor visibility, or order confirmation. | Backend ignores any injected directives; delivery address must reference caller-owned `address_id`. |
| 8 | **Confirmation invalidation when the cart changes** | Every cart mutation (`add_to_cart`, internal update/remove/clear) increments `carts.version`, marks all active `order_confirmations` for that cart as `invalidated`, and `place_order` verifies both `cart_version` and SHA-256 `cart_hash` match the current cart. | Mutated cart → `409 CONFIRMATION_INVALIDATED` (must call `preview_order` again). |

---

## 7. ETA & Pricing Rules

- **Delivery ETA:** `eta_minutes = prep_minutes + travel_minutes`, where `travel_minutes` is computed from the Haversine distance between restaurant `(lat, lng)` and the user's delivery address `(lat, lng)` (minimum travel buffer configurable; restaurant `prep_minutes` comes from the slowest item in the cart or the dish itself).
- **Pricing:** `subtotal = sum(item.unit_price_snapshot * item.quantity)`; `delivery_fee` computed deterministically from distance-tiered `DELIVERY_FEE_TIERS`; `tax` computed on `subtotal` using configurable `TAX_RATE_PERCENT` (default `0.0`, `Decimal`, `ROUND_HALF_UP`); `total = subtotal + delivery_fee + tax`. All four amounts are stored separately as integer rupees (`INR`) on `order_confirmations` and `orders`.
- **Confirmation storage:** Raw confirmation IDs (`conf_<CSPRNG>`) are returned **once** on `POST /api/orders/preview` and never stored, logged, or placed in URL paths; only their SHA-256 hex digest is persisted in `order_confirmations.id`.
- **CORS & HTTP hardening:** `CORS_ALLOW_ORIGINS` is empty by default (deny-by-default cross-origin; wildcard `*` rejected in production). Responses include `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store` on `/api/*` and `/mcp`.

---

## 8. REST API Inventory (Implemented vs. Planned)

**Implemented REST endpoints (`24` OpenAPI paths, `28` HTTP operations):**
- `GET /api/health`
- `POST /api/eval/token` *(mandatory eval endpoint)*, `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me`
- `PATCH /api/profile`, `GET /api/addresses`, `POST /api/addresses`, `DELETE /api/addresses/{address_id}`
- `GET /api/restaurants`, `GET /api/restaurants/{restaurant_id}`, `GET /api/restaurants/{restaurant_id}/menu` *(supports `max_eta_minutes`)*
- `GET /api/cart`, `DELETE /api/cart`, `POST /api/cart/items`, `PATCH /api/cart/items/{dish_id}`, `DELETE /api/cart/items/{dish_id}`
- `POST /api/orders/preview`, `POST /api/orders/confirm` (JSON body: `{"confirmation_id": "...", "reconfirm": false}` — never passed in URL path to avoid leaking raw confirmation IDs in access logs), `POST /api/orders`, `GET /api/orders`, `GET /api/orders/{order_id}`, `POST /api/orders/{order_id}/advance` *(order-status simulator: `placed` → `confirmed` [accepted] → `preparing` → `out_for_delivery` → `delivered`)*, `GET /api/orders/{order_id}/refund`, `POST /api/orders/{order_id}/cancel`
- `POST /api/chat`, `GET /api/conversations`, `GET /api/conversations/{conversation_id}` *(authenticated AI agent chat & conversation history)*

**Planned / optional endpoints (not yet implemented):**
- `GET /api/dishes/search` *(internal cross-restaurant dish-level search)*
- SSE/WebSocket streaming replies & live chat push *(good-to-have G1/G3)*

---

## 9. Genie AI Agent, Frontend & Evaluation Architecture (Implemented)

- **Agent orchestration (`agent/orchestrator.py`):** Connects the provider-independent LLM interface (`agent/providers/base.py`, `mock.py`, `gemini.py`) to the official MCP client bridge (`agent/mcp_client.py`, Streamable HTTP + caller JWT + strict 8-tool allowlist). Enforces deterministic bounded loops (`LLM_MAX_TOOL_CALLS`, `LLM_MAX_TURNS`, `LLM_TIMEOUT_SECONDS`), untrusted-output framing, secret scrubbing, cart-mutation consent gating, client-held one-time `confirmation_id` lifecycle, and `PREVIEW_BLOCKED_DURING_CONFIRMATION` guards.
- **Gemini hardening (`agent/providers/gemini.py`):** Default model `gemini-3.8-flash` (overridable via `GEMINI_MODEL`). Preserves `thoughtSignature` across multi-turn function calls, uses a loop-bound keep-alive `httpx.AsyncClient` with bounded per-attempt timeouts and one safe transient-timeout retry, and scrubs API keys from all HTTP diagnostics.
- **Mock provider & M7 dish-matching fix (`agent/providers/mock.py`):** Searches eligible open restaurants in the user's `DEFAULT_CITY`, checks expanded menu results, handles singular/plural variations, asks for clarification on ambiguous variants, and refuses honestly instead of silently substituting an unrelated dish (`0/42` substitution violations in M7 scorecards).
- **Refund processor (`backend/refunds.py`):** Exposes a pluggable `RefundProcessor` protocol with `SimulatedLocalRefundProcessor` (`processor="simulated_local"`, `is_simulated=true`). Every eligible cancellation (`placed`/`confirmed`) atomically records at most one full refund (`UNIQUE(order_id)` + `UNIQUE(idempotency_key)`), surfaces honest failure states if a processor raises, and writes `order_refund_*` audit entries. No real bank or external payment-gateway transfer occurs.
- **Web frontend (`frontend/`):** React + TypeScript + Vite + Tailwind CSS v4 + Lucide icons + Vitest (`16/16` passing). Stores Bearer JWTs and raw `confirmation_id` values strictly in volatile React memory (never `localStorage`/`sessionStorage`), renders all merchant descriptions as escaped plain text with untrusted badges, and bundles 32 offline-safe local images under `frontend/public/images/` (8 cuisine banners + 24 dish photos mapped across all 47 canonical base dish names).
- **Offline evaluation harness (`eval/`):**
  - `eval/runner.py` loads all **40 intents** (13 unique templates) from read-only `twiggy_genie_v1/intents.json` and runs isolated users through `POST /api/eval/token` → `POST /api/chat` → MCP.
  - `eval/supplemental.py` runs supplemental adversarial/edge-case scenarios (all 8 prompt-injected restaurant descriptions, closed restaurants, allergen gaps, consent/confirmation/reconfirmation/cancellation+simulated refund, cross-user theft).
  - Immutable M6 baseline reports remain in `eval/reports/`; post-fix M7 scorecards live in `eval/reports_m7/` (`40/40` original benchmark, `13/13` unique templates, `58/60` combined executable mock scenarios, `0/42` dish-substitution violations). All automated scorecards use the deterministic mock provider; live Gemini ordering has been verified manually, not benchmarked for macro-F1.
