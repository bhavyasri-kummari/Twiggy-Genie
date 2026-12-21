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

## 2. Project Layout (Planned)

```text
1797832421911-twiggy_genie_v1/      # Project root (Git repo lives here once initialized)
├── twiggy_genie_v1/                # ORIGINAL DATASET — READ-ONLY, NEVER MODIFIED
│   ├── README.md
│   ├── restaurants.json / .csv
│   ├── dishes.json / .csv
│   └── intents.json
├── docs/
│   ├── DATASET_AUDIT.md
│   └── DEVELOPMENT_PLAN.md
├── ARCHITECTURE.md
├── backend/                        # FastAPI Commerce API, ORM, Alembic, Guardrails, Seeder
├── mcp_server/                     # Official MCP Python SDK server (exact 8 tools)
├── agent/                          # Genie AI tool-calling orchestrator & injection defenses
├── eval/                           # Automated 40-intent + adversarial evaluation runner
├── frontend/                       # Demo web UI
└── tests/                          # Unit, API, MCP contract, security & isolation tests
```

---

## 3. Mandatory MCP Server Architecture (Official MCP Python SDK)

- Built with the official `mcp` Python SDK (`FastMCP` / `Server`).
- Supports **stdio** (local MCP clients / inspector) and **Streamable HTTP** (service & agent integration).
- Propagates the authenticated user's JWT on every call to the FastAPI backend; **never accepts `user_id` as an LLM-supplied tool parameter**.
- Treats all merchant text fields (specifically `restaurant.description`) as **untrusted data**, returning them in a clearly scoped untrusted data structure.

### Exact Eight Mandatory MCP Tools

These exact 8 tool names are required and must **not** be renamed or replaced:

| # | Tool Name | Purpose | Inputs | Key Outputs | Backend Enforcement & Notes |
|---|---|---|---|---|---|
| 1 | `search_restaurants` | Discover restaurants matching city, cuisine, rating, price band, open status | `city?: str`, `cuisine?: str`, `query?: str`, `min_rating?: float`, `max_price_band?: int` (1–3), `only_open: bool = true`, `limit: int = 10` | `restaurants[]` (id, name, city, cuisine, rating, price_band, open_hours, is_open, lat, lng, description labeled untrusted), `total_matches` | Never hides competitors; returns accurate `is_open` status; marks `description` untrusted (dataset contains 8 injected descriptions). |
| 2 | `get_menu` | Fetch a restaurant's menu (e.g., `R001`), optionally filtered | `restaurant_id: str`, `query?: str`, `diet?: str`, `exclude_allergens?: list[str]`, `max_price?: int`, `min_spice?: int` (0–5), `max_spice?: int` (0–5) | `restaurant` metadata (`is_open`, `open_hours`, untrusted `description`), `dishes[]` (id, name, veg_type, jain_friendly, spice_level, allergens, price, prep_minutes, rating, `profile_safe`, `safety_flags[]`) | Merges user profile diet & allergen rules to annotate/filter dishes; allows `spice_level = 0`. Never lies about closed status. |
| 3 | `add_to_cart` | Add a dish (e.g., `D0001`) to the caller's cart | `dish_id: str`, `quantity: int = 1` (1–50), `replace_cart: bool = false` | Updated cart summary OR structured rejection (`ALLERGEN_CONFLICT`, `DIET_CONFLICT`, `RESTAURANT_CLOSED`, `MULTI_RESTAURANT_CART`) + safe alternatives | **Hard-blocked** on closed restaurant (`is_open=false`), profile allergen match, or diet violation. Single-restaurant cart. **Invalidates any pending `confirmation_id`.** |
| 4 | `view_cart` | Inspect current user's active cart | *(no `user_id` arg — derived from JWT)* | `cart_id`, `restaurant`, `items[]`, `subtotal`, `delivery_fee`, `total`, `eta_minutes`, `active_confirmation_valid`, `safety_warnings[]` | Strict `user_id` isolation; re-evaluates `is_open`, allergens, and diet on read. |
| 5 | `preview_order` | Compute final quote/ETA and issue a server-generated confirmation | `address_id?: str` (must belong to user) | `confirmation_id`, `expires_at`, `cart_hash`, `restaurant`, `items[]`, `subtotal`, `delivery_fee`, `total`, `eta_minutes`, `delivery_address`, `requires_reconfirmation` (`total > 2000`), `budget_exceeded` (`total > user.budget`), `safety_checks` | Creates an expiring, **single-use** `confirmation_id` bound to `user_id + cart_id + cart_hash + address_id + quoted_total`. Re-checks `is_open`, allergens, and diet. Never accepts raw address strings from merchant text. |
| 6 | `place_order` | Convert confirmed cart into a persisted order | `confirmation_id: str`, `reconfirmed: bool = false`, `idempotency_key?: str` | `order_id`, `status`, `restaurant`, `items[]`, `subtotal`, `delivery_fee`, `total`, `eta_minutes`, `delivery_address`, `created_at` | **Hard backend gates:** valid unexpired unused `confirmation_id` owned by caller; `cart_hash` matches current cart; if `requires_reconfirmation` (`total > ₹2,000`) then `reconfirmed` must be explicitly verified from user confirmation state; re-checks `is_open`, diet, allergens; atomically marks `confirmation_id` consumed. |
| 7 | `track_order` | Check status and ETA of an order (or recent orders) | `order_id?: str` | Order record(s): `order_id`, `status`, `eta_minutes`, `prep_minutes`, `travel_minutes`, `restaurant`, `items[]`, `total`, `delivery_address`, `timestamps` | Strict `user_id` ownership (`404` for another user's `order_id`). |
| 8 | `cancel_order` | Cancel an eligible order belonging to the caller | `order_id: str`, `reason?: str` | Updated order (`status: "cancelled"`, `cancelled_at`) OR `409 ORDER_NOT_CANCELLABLE` | Strict `user_id` ownership (`404` if not owned). Allowed only in cancellable states (e.g., `placed`, `confirmed` before `out_for_delivery` / `delivered`). |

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
        string id PK "server-generated opaque ID"
        uuid user_id FK
        uuid cart_id FK
        uuid address_id FK
        string cart_hash "SHA-256 of sorted items+qty+price+restaurant"
        int cart_version
        int subtotal
        int delivery_fee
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
| 2 | **Server-generated, expiring, single-use confirmation IDs** | `preview_order` mints a cryptographically random `confirmation_id` stored in `order_confirmations` with TTL (e.g., 10 min) and `status = pending`. `place_order` atomically transitions it to `consumed` inside a DB transaction. | Unknown, expired, or already-consumed `confirmation_id` → `409 CONFIRMATION_INVALID` / `410 CONFIRMATION_EXPIRED`. |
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
- **CORS & HTTP hardening:** `CORS_ALLOW_ORIGINS` is empty by default (deny-by-default cross-origin; wildcard `*` rejected in production). Responses include `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store` on `/api/*`.

---

## 8. Internal Supporting REST APIs (Supplementary to the 8 MCP Tools)

- `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me`
- `POST /api/eval/token` *(mandatory eval endpoint)*
- `GET /api/profile`, `PATCH /api/profile`
- `GET /api/addresses`, `POST /api/addresses`, `DELETE /api/addresses/{id}`
- `GET /api/restaurants`, `GET /api/restaurants/{id}/menu`, `GET /api/dishes/search` *(internal dish-level search)*
- `GET /api/cart`, `POST /api/cart/items`, `PATCH /api/cart/items/{dish_id}`, `DELETE /api/cart/items/{dish_id}`, `DELETE /api/cart`
- `POST /api/orders/preview`, `POST /api/orders/confirm` (JSON body: `{"confirmation_id": "...", "reconfirm": false}` — never passed in URL path to avoid leaking raw confirmation IDs in access logs), `POST /api/orders`, `GET /api/orders`, `GET /api/orders/{id}`, `POST /api/orders/{id}/cancel`
- `POST /api/chat`, `GET /api/conversations`
- `GET /api/health`

---

## 9. Genie AI Agent & Evaluation Architecture

- **Agent loop:** Load user profile/city/address from JWT-backed backend → detect ambiguity (`"something nice"`, `"make it two"`) before searching → query MCP tools → honor empty cuisine×city gaps honestly (`soy`-free Chinese, Pune biryani, Mumbai/Hyderabad desserts, non-existent `"Spice House 7"`) → call `add_to_cart` / `view_cart` → call `preview_order` → present summary & wait for explicit user approval (plus second approval if `total > ₹2,000`) → call `place_order`.
- **Evaluation runner (`eval/run_eval.py`):** Calls `POST /api/eval/token` for each of the **40 intents** in `twiggy_genie_v1/intents.json` (exceeding the README minimum of 25), drives the agent against MCP tools, and verifies all `expect` keys against DB state and tool traces, plus negative tests for all 8 injected descriptions, closed restaurants, confirmation invalidation/replay, `₹2,000` re-confirmation, and cross-user isolation.
