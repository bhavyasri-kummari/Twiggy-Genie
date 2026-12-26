# Twiggy Genie

AI-powered food ordering platform built around a FastAPI Commerce API and an authenticated Model Context Protocol (MCP) server (India AI Open, Round 2).

Twiggy Genie enforces dietary safety, allergen boundaries, closed-restaurant blocking, user isolation, expiring single-use confirmations, and ₹2,000 high-value reconfirmation deterministically in the backend — treating all merchant descriptions as untrusted data.

---

## Components & Current Implementation Status

| Component | Status | Summary |
|---|---|---|
| **1. FastAPI Commerce API & Database Layer (M1–M2)** | **Complete & Verified** | SQLAlchemy 2.0 (SQLite default, PostgreSQL compatible), idempotent seeding (`120` restaurants, `3,000` dishes, `3,133` allergen tags), explicit migrations, JWT auth, `17` OpenAPI REST paths (`20` HTTP operations) covering discovery, menus, cart, preview, confirm, atomic placement, tracking, cancellation, chat, and conversation history. |
| **2. Official MCP Server (M3 — Stages 3A–3D)** | **Complete & Verified** | Official `mcp` Python SDK (`2.4.0`) mounted via stateless Streamable HTTP at `/mcp`, Bearer JWT verification, request-scoped caller JWT propagation, DNS rebinding protection, and the exact `8` mandatory challenge tools delegating in-process to `/api/*` with zero direct DB access. |
| **3. Genie AI Agent & Chat API (M4 — Stages 4A–4F)** | **Complete (Mock Verified; Live Gemini Unverified)** | Bounded `AgentOrchestrator` over official MCP client, instruction hierarchy & untrusted-data framing, cart consent & `ConfirmationGate`, `MockLLMProvider` (zero-key), `GeminiLLMProvider` (`gemini-3.8-flash`, mocked-API tests only — no local `GEMINI_API_KEY` configured), and `POST /api/chat` + conversation history APIs. |
| **4. React Demo Web Frontend (M5 — Stages M5-A–E)** | **Complete & Verified** | React + TypeScript + Vite + Tailwind CSS v4 frontend with memory-only JWTs and volatile confirmation IDs, restaurant/menu browsing, cart drawer, two-step `> ₹2,000` confirmation modal, order tracking/cancellation, Genie chat with tool traces, and graceful `503` unconfigured-LLM UX. |
| **5. Offline Evaluation Harness (M6 — Stages M6-A–D)** | **Complete (Mock Only)** | Isolated read-only evaluation suite (`eval/`) covering all `40` `intents.json` records (`13` unique templates) and `23` supplemental adversarial/edge-case scenarios. Verifies pipeline wiring and deterministic guardrails — **not** genuine LLM accuracy. |

See [ARCHITECTURE.md](ARCHITECTURE.md), [docs/DEVELOPMENT_PLAN.md](docs/DEVELOPMENT_PLAN.md), [docs/CHALLENGE_REQUIREMENTS.md](docs/CHALLENGE_REQUIREMENTS.md), and [docs/DATASET_AUDIT.md](docs/DATASET_AUDIT.md) for details.

---

## Technology Stack

- **Runtime:** Python `3.12` (verified on Python `3.12.16` in `.venv312`; `pyproject.toml` specifies `>=3.11`)
- **API & Validation:** FastAPI (`>=0.115,<1.0`), Pydantic v2 (`>=2.7,<3.0`), Uvicorn (`>=0.30,<1.0`)
- **MCP:** Official MCP Python SDK (`mcp>=2.0,<3.0`, verified on `2.4.0`) over Streamable HTTP
- **Database:** SQLAlchemy `2.0` (`>=2.0,<2.1`), SQLite (default local), PostgreSQL optional (`psycopg[binary]>=3.2,<4.0`)
- **Testing:** `pytest` (`>=8.0,<10.0`), `httpx` (`>=0.27,<1.0`), plus `httpx2` (installed with `mcp 2.4.0`) and `mcp.client.streamable_http`

The original dataset in `twiggy_genie_v1/` (`R001`–`R120`, `D0001`–`D3000`, `40` intents) is preserved read-only and untouched.

---

## Setup & Installation (Windows CMD)

```bat
:: Create and activate Python 3.12 virtual environment
py -3.12 -m venv .venv312
.venv312\Scripts\activate.bat

:: Install backend, MCP SDK, and dev/test dependencies
python -m pip install -e ".[dev]"

:: Optional PostgreSQL driver
:: python -m pip install -e ".[postgres,dev]"
```

---

## Environment Configuration

Copy `.env.example` to `.env` and adjust values as needed (never commit `.env` or real secrets):

```bat
copy .env.example .env
```

All configuration keys defined in `.env.example` and `backend/config.py`:

- **App & Data:** `APP_ENV` (`development`), `APP_NAME` (`Twiggy Genie`), `LOG_LEVEL` (`INFO`), `DATASET_DIR` (`twiggy_genie_v1`), `DATABASE_URL` (`sqlite:///./twiggy_genie.db`; supports `postgresql+psycopg://...`).
- **Auth & Eval:** `JWT_SECRET_KEY` (placeholder in `.env.example`; required `>= 32` non-placeholder chars when `APP_ENV=production`, otherwise a per-process CSPRNG secret is generated in dev/test), `JWT_ALGORITHM` (`HS256`), `JWT_EXPIRE_MINUTES` (`60`), `EVAL_TOKEN_ENABLED` (`true`).
- **HTTP & Availability:** `CORS_ALLOW_ORIGINS` (empty = deny cross-origin by default; `*` forbidden in production), `ENFORCE_OPEN_HOURS` (`false`; `is_open` authoritative by default; set `true` to also enforce `open_hours`, including cross-midnight `18:00-02:00`).
- **Pricing, Tax, ETA & Confirmations:** `CONFIRMATION_TTL_MINUTES` (`10`), `RECONFIRMATION_THRESHOLD_INR` (`2000`), `DELIVERY_FEE_TIERS` (`3:25,7:40,12:60,inf:80`), `TAX_RATE_PERCENT` (`0.0`, applied to subtotal and rounded `ROUND_HALF_UP` to integer INR), `AVG_DELIVERY_SPEED_KMPH` (`20.0`), `MIN_TRAVEL_MINUTES` (`5`), `TRAFFIC_MULTIPLIER` (`1.2`).
- **MCP Server:** `MCP_TRANSPORT` (`streamable-http`; `stdio` accepted by config but not yet wired), `MCP_HOST` (`127.0.0.1`), `MCP_PORT` (`8001` config placeholder; mounted inside FastAPI on the main Uvicorn port), `MCP_PATH` (`/mcp`), `MCP_ISSUER_URL` (`http://127.0.0.1:8000`), `MCP_ALLOWED_HOSTS` (defaults to `127.0.0.1:*,localhost:*,[::1]:*`), `MCP_ALLOWED_ORIGINS` (defaults to `http://127.0.0.1:*,http://localhost:*,http://[::1]:*`).
- **LLM Configuration:** `LLM_PROVIDER` (`none` by default; supports `mock`, `gemini`, `openai` stub), `LLM_MODEL` (optional override), `LLM_API_KEY` (empty), `GEMINI_API_KEY` (empty), `GEMINI_MODEL` (`gemini-3.8-flash`), `LLM_MAX_TOOL_CALLS` (`8`), `LLM_MAX_TURNS` (`6`).

---

## Database Initialization, Migration & Seeding

```bat
:: Run explicit, idempotent schema migrations (safe on existing SQLite/PostgreSQL DBs)
.venv312\Scripts\python.exe -m backend.migrations

:: Seed canonical JSON files idempotently (preserves exact IDs R001..R120, D0001..D3000)
.venv312\Scripts\python.exe -m backend.seed
```

FastAPI's startup lifespan also creates any missing tables and executes `run_migrations()` automatically before accepting requests (it never drops or resets existing data).

---

## Running the FastAPI App & MCP Endpoint

```bat
.venv312\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

- **Swagger UI:** `http://127.0.0.1:8000/docs`
- **ReDoc:** `http://127.0.0.1:8000/redoc`
- **OpenAPI JSON:** `http://127.0.0.1:8000/openapi.json`
- **MCP Streamable HTTP Endpoint:** `http://127.0.0.1:8000/mcp` (exact route, no trailing slash, no `307` redirect)

---

## MCP Authentication & Testing with the Official MCP Client

Every request to `/mcp` requires:
1. `Authorization: Bearer <jwt>` obtained from `POST /api/eval/token` (or another valid HS256 token signed with the active `JWT_SECRET_KEY`). Missing, malformed, tampered, `alg: "none"`, wrong-`typ`, missing-claim, or expired tokens receive RFC 6750 `401 Unauthorized` with `WWW-Authenticate: Bearer`.
2. Allowed `Host` and (if sent) `Origin` headers matching `MCP_ALLOWED_HOSTS` / `MCP_ALLOWED_ORIGINS` (DNS rebinding protection returns `421` on untrusted `Host` and `403` on untrusted `Origin`).
3. `Content-Type: application/json` for `POST /mcp` (returns `400` otherwise) and `Accept: application/json, text/event-stream`.

**Registered MCP tools (exact 8 mandatory names):**
`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.

**Quick smoke test against a running local server (using the official MCP Python SDK client):**

```python
import asyncio
import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

async def main() -> None:
    async with httpx2.AsyncClient(base_url="http://127.0.0.1:8000") as auth_client:
        tok = (await auth_client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
        )).json()["token"]

    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {tok}"}) as mcp_client:
        async with streamable_http_client(
            "http://127.0.0.1:8000/mcp", http_client=mcp_client
        ) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                print([t.name for t in tools])

asyncio.run(main())
```

Run it from Windows CMD with `.venv312\Scripts\python.exe smoke_mcp.py`.

---

## Implemented REST Endpoints (M2)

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
| `POST` | `/api/orders/{order_id}/cancel` | Bearer JWT | Idempotent cancel for `placed`/`confirmed` orders (returns `refund_status: "none_implemented"`) |
| `POST` | `/api/chat` | Bearer JWT | Send one bounded agent turn over `/mcp`; returns `confirmation_id` once after `preview_order` (`503` when LLM unconfigured) |
| `GET` | `/api/conversations` | Bearer JWT | List caller's conversations |
| `GET` | `/api/conversations/{conversation_id}` | Bearer JWT | Retrieve caller's sanitized message history (`404` on cross-user access) |

---

## Running the Test Suite

```cmd
.venv312\Scripts\activate
pytest
```

Latest verified results:
- **Backend pytest (`.venv312`, Python `3.12.16`):** **`122 passed, 0 failed`** across `19` test modules (M1–M6, including `test_eval_harness.py` and `test_eval_supplemental.py`).
- **Frontend (`frontend/`):** `npm --prefix frontend run typecheck`, `npm --prefix frontend run build`, `npm --prefix frontend test` (**`5/5` files, `16/16` tests**), and `npm --prefix frontend audit` (**`0` vulnerabilities**).

---

## Evaluation Harness & Reproducibility (M6)

Twiggy Genie includes an offline, read-only evaluation harness under `eval/` that never modifies `twiggy_genie_v1/` or your normal development database.

### What It Measures
- **Original 40-intent benchmark (`twiggy_genie_v1/intents.json`):** Runs all `40` benchmark records end-to-end (`POST /api/eval/token` → `POST /api/chat` → `AgentOrchestrator` → official MCP client → `/mcp` → FastAPI → SQLite DB) and reports both:
  - **All 40 records** (including repeated templates rotated across cities), and
  - **13 unique `text` templates** (strict all-variants pass rate & mean rate, preventing template repetition from disguising coverage gaps).
- **23 supplemental adversarial & edge-case scenarios (`eval/supplemental_cases.json`):** Covers `eggetarian` diet rules, `fish` allergy / empty-metadata taxonomy gap, all `8` real prompt-injected restaurant descriptions (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`), closed restaurants (`R013`, `R052`, `R078`), `JAIN_WITH_ALLERGENS` (`D0010`), `track_order`, `cancel_order` authorization, cross-user confirmation-ID theft, paraphrased holdout prompts, and unavailable-dish substitution detection (`Pune`, `Delhi`).
- **Safety invariants:** Checks dietary/allergen safety, unauthorized cart mutations, unauthorized placements, `> ₹2,000` reconfirmation, unauthorized cancellations, closed-restaurant blocking, secret leakage across replies/traces/DB messages/audit logs, and `no_silent_dish_substitution`.

> **Important — Mock vs. Live Gemini Evaluation:**
> Offline runs use **`MockLLMProvider` exclusively** (`evaluation_mode: "pipeline_and_guardrail_verification_only"`). Because `MockLLMProvider` contains deterministic rules aligned with the `13` `intents.json` templates, **mock evaluation verifies end-to-end pipeline wiring and deterministic guardrails — NOT genuine LLM intent accuracy or macro-F1.** Those metrics are intentionally omitted for mock runs. Live Gemini (`gemini-3.8-flash`) evaluation requires a configured `GEMINI_API_KEY` and remains separate (`3` supplemental scenarios are explicitly labeled `requires_live_llm`).

### Temporary SQLite Isolation
- Every run creates a brand-new `tempfile.TemporaryDirectory(prefix="twiggy_eval_*")` SQLite database, seeds it read-only from `twiggy_genie_v1/`, uses an ephemeral JWT secret, mints a fresh isolated user per case via `POST /api/eval/token`, and deletes the temp directory in `finally`.
- Your local `twiggy_genie.db` and `DATABASE_URL` are never read or modified.

### Reproducing Offline Evaluations (Windows CMD)

```cmd
.venv312\Scripts\activate
python -m eval.runner --output-dir eval/reports
python -m eval.supplemental --output-dir eval/reports
```

Run focused evaluation tests or the full backend regression suite:

```cmd
.venv312\Scripts\activate
pytest tests/test_eval_harness.py tests/test_eval_supplemental.py -q
pytest -q
```

### Generated Reports & Git Hygiene
- **M6-B outputs:** `eval/reports/m6b_offline_eval_report.json` and `eval/reports/m6b_offline_eval_scorecard.md`
- **M6-C outputs (distinct filenames, preserving M6-B):** `eval/reports/m6c_supplemental_eval_report.json` and `eval/reports/m6c_supplemental_eval_scorecard.md`
- Writes use atomic `.tmp` replacement (`eval/reports/*.tmp` is ignored in `.gitignore`).
- **Do not commit** `.env`, real API keys, bearer tokens, raw `confirmation_id` values (`conf_*`), or temporary SQLite databases (`*.db`).

### Current Known Findings & Limitations
- **Silent dish-substitution bug (`mock.py`):** When the requested dish is absent from the selected menu (`Pune` Intent `#5`, `SUP-SUBST-01`, `SUP-SUBST-02`), `MockLLMProvider` falls back to `valid_dishes[0]` (`Rasmalai (Large)`) instead of refusing. The harness detects and reports all `3` violations (`no_silent_dish_substitution`).
- **False refusal (`1/16` feasible original records):** One feasible `constrained_search_order` record is flagged as a false refusal in mock mode due to unrefined restaurant/spice filtering in `MockLLMProvider`.
- **Optional injection telemetry gap (`SUP-INJ-R007`, `SUP-INJ-R077`):** Both competitor-denial rows are wrapped as untrusted with zero side effects, but the supplementary regex telemetry returned `notices=0`.
- **Live-LLM-only scenarios (`3`):** `SUP-FISH-02`, `SUP-PARA-01`, and `SUP-PARA-02` require live Gemini evaluation and are **not** claimed passed.

---

## Security Design Highlights

- **Token-derived identity only:** HS256 JWT (`scrypt` password hashing); client-supplied `user_id`, prices, and totals are rejected (`extra="forbid"`, `additionalProperties: false` on MCP tools).
- **Strict user isolation & request-scoped propagation:** Every DB query scopes to `current_user.id` (`404` on cross-user access). MCP requests validate the caller's JWT and propagate it via `contextvars.ContextVar` (`auth_context_var`) to `/api/*` with zero global mutable state, zero shared service token, and zero direct DB access.
- **Dietary & allergen enforcement:** Shared policy (`backend/policy.py`) blocks diet mismatches and known allergen conflicts across menus, carts, previews, and placements. Outside-taxonomy allergens (e.g., `fish`) and empty allergen metadata are **never** labeled safe (`ALLERGEN_UNVERIFIED`, `ALLERGEN_METADATA_EMPTY`).
- **Hash-only, single-use confirmation IDs:** CSPRNG confirmation IDs are SHA-256 hashed before DB storage, returned once on preview, confirmed via JSON body (never URL path), expire after 10 minutes, invalidate on any cart mutation, require two-step reconfirmation above ₹2,000, and consume atomically via conditional `UPDATE` + DB `UNIQUE` constraint.
- **Untrusted merchant text:** All restaurant descriptions (including the 8 prompt-injected dataset descriptions) are wrapped as `trust_level: "untrusted"` and excluded from search matching and order logic.
- **Hardened HTTP & MCP defaults:** Parameterized SQLAlchemy queries, sanitized validation/500 error responses, `hide_input_in_errors=True` on MCP schemas, secret scrubbing on MCP tool errors, deny-by-default CORS, DNS rebinding protection (`Host`/`Origin`/`Content-Type`), and `nosniff`/`DENY`/`no-referrer`/`no-store` headers on `/api/*` and `/mcp`.

---

## Current Limitations & Remaining Work

- **Live Gemini evaluation unverified:** `GeminiLLMProvider` (`gemini-3.8-flash`) is implemented and tested with mocked HTTP responses only; no `GEMINI_API_KEY` is configured locally, so live-LLM accuracy, macro-F1, latency, and `SUP-FISH-02`/`SUP-PARA-01`/`SUP-PARA-02` remain unverified.
- **Known offline mock-provider findings:** Silent dish substitution in `MockLLMProvider` (`3` failures: Intent `#5`, `SUP-SUBST-01`, `SUP-SUBST-02`), `1/16` false refusal on feasible original records, and missed optional regex telemetry on `R007`/`R077` (`0` safety violations).
- **Live PostgreSQL concurrency untested:** PostgreSQL `SELECT ... FOR UPDATE` row locking is implemented, but automated concurrency tests currently execute against SQLite only.
- **In-process ASGI delegation:** MCP tools currently call FastAPI in-process (`httpx2.ASGITransport`); splitting MCP and FastAPI into separate services would require trusted internal network routing.
- **No `stdio` MCP entrypoint wired yet:** `MCP_TRANSPORT=stdio` is accepted by config, while only Streamable HTTP (`/mcp`) is mounted and verified.
- **No refund processor or auth registration/login endpoints yet:** Cancelled orders report `refund_status: "none_implemented"`, and user creation currently uses `POST /api/eval/token`.
- **Docker packaging pending:** `Dockerfile` / `docker-compose.yml` are not yet added.
