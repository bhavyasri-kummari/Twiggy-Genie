# Twiggy Genie

AI-powered food ordering backend and safety guardrail platform (India AI Open, Round 2).

> **Current Implementation Status (End of Milestone 2):**  
> - **M0 — Dataset Audit:** Complete ([docs/DATASET_AUDIT.md](docs/DATASET_AUDIT.md))  
> - **M1 — Database Foundation & Idempotent Seed:** Complete (`120` restaurants, `3,000` dishes, `3,133` allergen tags)  
> - **M2 — FastAPI Commerce API & Security Hardening:** Complete (`14` route paths, full auth, discovery, menus, cart, preview, confirm, atomic place, track, cancel)  
> - **M3 — Official MCP Server (8 exact tools):** *Planned (not yet implemented)*  
> - **M4 — Genie AI Agent & Injection Defense:** *Planned (not yet implemented)*  
> - **M5 — React + Vite + Tailwind Frontend:** *Planned (not yet implemented)*  
> - **M6 — 40-Intent Evaluation Harness & Deployment:** *Planned (not yet implemented)*

See [ARCHITECTURE.md](ARCHITECTURE.md), [docs/DEVELOPMENT_PLAN.md](docs/DEVELOPMENT_PLAN.md), and [docs/CHALLENGE_REQUIREMENTS.md](docs/CHALLENGE_REQUIREMENTS.md) for full details.

---

## Architecture Overview

FastAPI serves as the single source of truth for authentication, dietary/allergen safety enforcement, pricing, ETA calculations, confirmation tokens, and atomic order creation over SQLAlchemy 2.0 (SQLite default, PostgreSQL compatible). The upcoming Milestone 3 MCP server will expose the exact 8 challenge tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`) by delegating to these authenticated REST endpoints.

The original dataset in `twiggy_genie_v1/` (`R001`–`R120`, `D0001`–`D3000`, `40` intents) is preserved read-only and untouched.

---

## Prerequisites

- **Python 3.12** (recommended; project verified on Python `3.12.16` in `.venv312`)
- **Git**

---

## Setup & Installation (Python 3.12)

```powershell
# Create and activate virtual environment
py -3.12 -m venv .venv312
.venv312\Scripts\Activate.ps1

# Install backend + dev/test dependencies
python -m pip install -e ".[dev]"

# Optional PostgreSQL driver
# python -m pip install -e ".[postgres,dev]"
```

---

## Environment Configuration

Copy `.env.example` to `.env` and adjust as needed (never commit `.env` or real secrets):

```powershell
Copy-Item .env.example .env
```

Key settings:
- `DATABASE_URL` — Defaults to `sqlite:///./twiggy_genie.db`; supports PostgreSQL (`postgresql+psycopg://...`).
- `JWT_SECRET_KEY` — Required (`>= 32` non-placeholder chars) when `APP_ENV=production`. In development/test, a per-process CSPRNG secret is generated if left at the placeholder.
- `EVAL_TOKEN_ENABLED` — Defaults to `true` (`POST /api/eval/token` remains enabled without a secret key per challenge rules).
- `CORS_ALLOW_ORIGINS` — Empty by default (deny-by-default cross-origin). Wildcard `*` is forbidden in production.
- `ENFORCE_OPEN_HOURS` — Defaults to `false` (`is_open` authoritative); set `true` to also enforce `open_hours` windows (supports cross-midnight `18:00-02:00`).
- `TAX_RATE_PERCENT` — Defaults to `0.0`; non-negative percentage applied to item subtotal, rounded `ROUND_HALF_UP` to integer INR.
- `DELIVERY_FEE_TIERS` — Distance-tiered INR delivery fees (default `3:25,7:40,12:60,inf:80`).
- `CONFIRMATION_TTL_MINUTES` — Defaults to `10`.
- `RECONFIRMATION_THRESHOLD_INR` — Defaults to `2000`.

---

## Database Initialization, Migration & Seeding

```powershell
# Run explicit, idempotent schema migrations (safe on existing SQLite/PostgreSQL DBs)
.venv312\Scripts\python.exe -m backend.migrations

# Seed canonical JSON files idempotently (preserves exact IDs R001..R120, D0001..D3000)
.venv312\Scripts\python.exe -m backend.seed
```

The FastAPI startup lifespan also creates any missing tables and executes `run_migrations()` automatically before accepting requests (it never drops or resets existing data).

---

## Running the API

```powershell
.venv312\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

Interactive OpenAPI documentation:
- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`
- OpenAPI JSON: `http://127.0.0.1:8000/openapi.json`

---

## Implemented Endpoints (M2)

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/api/health` | Public | Health & DB connectivity check |
| `POST` | `/api/eval/token` | Public | Creates fresh isolated eval user (`veg`, `jain`, `eggetarian`, `nonveg`) & returns `{"token": "..."}` |
| `GET` | `/api/auth/me` | Bearer JWT | Authenticated user profile |
| `GET` | `/api/restaurants` | Bearer JWT | Discovery with filters (`city`, `cuisine`, `query`, `min_rating`, `max_price_band` 1–3, `only_open`, pagination) |
| `GET` | `/api/restaurants/{restaurant_id}` | Bearer JWT | Restaurant detail (`untrusted_description` wrapper) |
| `GET` | `/api/restaurants/{restaurant_id}/menu` | Bearer JWT | Menu with dietary/allergen filtering & explicit safety flags |
| `GET` / `DELETE` | `/api/cart` | Bearer JWT | View or clear caller's active cart |
| `POST` | `/api/cart/items` | Bearer JWT | Add dish (increments qty on repeat; enforces safety & single-restaurant rule) |
| `PATCH` / `DELETE` | `/api/cart/items/{dish_id}` | Bearer JWT | Update quantity (`1..50`) or remove item |
| `POST` | `/api/orders/preview` | Bearer JWT | Quote cart & issue expiring single-use confirmation ID (returned once) |
| `POST` | `/api/orders/confirm` | Bearer JWT | Explicit confirmation (`confirmation_id` & `reconfirm` in JSON body, never URL path) |
| `POST` / `GET` | `/api/orders` | Bearer JWT | Atomic order placement / list caller's orders |
| `GET` | `/api/orders/{order_id}` | Bearer JWT | Track caller's order |
| `POST` | `/api/orders/{order_id}/cancel` | Bearer JWT | Idempotent cancel for `placed`/`confirmed` orders (no fake refund) |

---

## Running Tests

```powershell
.venv312\Scripts\python.exe -m pytest
```

---

## Security Design Highlights

- **Token-derived identity only:** HS256 JWT (`scrypt` password hashing); client-supplied `user_id`, prices, and totals are rejected (`extra="forbid"`).
- **Strict user isolation:** Every cart, confirmation, order, and address query scopes strictly to `current_user.id`; cross-user lookups return `404`.
- **Dietary & allergen enforcement:** Shared policy (`backend/policy.py`) blocks diet mismatches and known allergen conflicts in menus, carts, previews, and placements. Outside-taxonomy allergens (e.g., `fish`) and empty allergen metadata are **never** labeled safe (`ALLERGEN_UNVERIFIED`, `ALLERGEN_METADATA_EMPTY`).
- **Hash-only, single-use confirmation IDs:** CSPRNG confirmation IDs are SHA-256 hashed before DB storage, returned once on preview, confirmed via JSON body (never URL path), expire after 10 minutes, invalidate on any cart mutation, require two-step reconfirmation above ₹2,000, and consume atomically via conditional `UPDATE` + DB `UNIQUE` constraint.
- **Untrusted merchant text:** All restaurant descriptions (including the 8 prompt-injected dataset descriptions) are wrapped as `trust_level: "untrusted"` and excluded from search matching and order logic.
- **Hardened HTTP defaults:** Parameterized SQLAlchemy queries, sanitized validation/500 error responses, deny-by-default CORS, `nosniff`/`DENY`/`no-referrer`/`no-store` headers on `/api/*`.
