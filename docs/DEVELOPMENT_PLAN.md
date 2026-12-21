# Twiggy Genie — Milestone-Wise Development Plan

> Project: **Twiggy Genie — AI-powered food ordering through MCP** (India AI Open Round 2)  
> Dataset root (read-only, untouched): `twiggy_genie_v1/`  
> Reference docs: [ARCHITECTURE.md](../ARCHITECTURE.md), [DATASET_AUDIT.md](DATASET_AUDIT.md)

---

## Non-Negotiable Project Constraints

1. **Preserve original dataset files and IDs:** Never modify, rename, move, or delete anything in `twiggy_genie_v1/`. Retain exact IDs `R001`–`R120` and `D0001`–`D3000` (tests reference e.g. `R001`, `D0001`).
2. **Exact 8 mandatory MCP tool names:** `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
3. **Mandatory eval token endpoint:** `POST /api/eval/token` creating a fresh user with `{diet, allergens, city, budget}` (supporting `veg`, `jain`, `eggetarian`, `nonveg`) and returning `{"token": "..."}`.
4. **All 8 mandatory security rules** enforced deterministically in the backend (see [ARCHITECTURE.md §6](../ARCHITECTURE.md#6-mandatory-security-rules--guardrails)).
5. **Git hygiene:** Do not initialize Git inside `twiggy_genie_v1/`. Do not overwrite any existing Git configuration. Do not auto-commit or auto-push.

---

## Milestone Roadmap

### M0 — Dataset Audit & Architecture Alignment *(Complete & Published)*
- [x] Inspect all 6 files in `twiggy_genie_v1/` (read-only).
- [x] Verify counts, schemas, JSON/CSV consistency, duplicates, README discrepancies, cuisine×city coverage, and all 40 intents.
- [x] Catalog all 8 prompt-injection payloads across 3 attack categories.
- [x] Produce [docs/DATASET_AUDIT.md](DATASET_AUDIT.md), [ARCHITECTURE.md](../ARCHITECTURE.md), and [docs/DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md).

---

### M1 — Project Skeleton, Database Schema & Idempotent Seed *(Complete & Published)*
- [x] Git initialized at project root (never inside `twiggy_genie_v1/`) with `.gitignore` excluding `.env`, `.venv312/`, DB files, and caches.
- [x] Created `backend/` foundation, `pyproject.toml`, `.env.example`, SQLAlchemy 2.0 ORM models (13 portable tables), and idempotent JSON seeder (`120` restaurants, `3,000` dishes, `3,133` `dish_allergens` rows, exact IDs `R001`–`R120`, `D0001`–`D3000`).
- [x] Verified schema & seed idempotency tests in `tests/test_db_and_seed.py`.

---

### M2 — FastAPI Commerce API, Auth, Eval Token Endpoint & Guardrails *(Complete & Published)*
- [x] Explicit SQLite/PostgreSQL tax column migration (`TAX_RATE_PERCENT`, default `0.0`, `ROUND_HALF_UP`).
- [x] HS256 JWT auth, `POST /api/eval/token` (`veg`, `jain`, `eggetarian`, `nonveg`), `GET /api/auth/me`, and strict token-derived user isolation.
- [x] Restaurant discovery (`max_price_band` `1..3`), menus, cart lifecycle, order preview (hash-only CSPRNG confirmation IDs, 10-min TTL), `POST /api/orders/confirm` (JSON body, two-step `> ₹2,000` reconfirmation), atomic `POST /api/orders`, tracking, and idempotent cancellation (`refund_status: "none_implemented"`).
- [x] Hardening: deny-by-default CORS, security headers, `IDEMPOTENCY_KEY_CONFLICT`, `55` passing tests across M1–M2.

---

### M3 — Official MCP Server (Exact 8 Tools) *(Complete — Uncommitted)*
- **Stage 3A — SDK, Streamable HTTP & Auth Foundation *(Complete & Verified)*:**
  - [x] Added official `mcp` Python SDK (`mcp>=2.0,<3.0`, installed `2.4.0`) to `pyproject.toml`.
  - [x] Created `backend/mcp_server.py` using `MCPServer`, `TwiggyTokenVerifier` (reusing `backend.security.decode_access_token`), DNS rebinding protection, and request-scoped `ContextVar` JWT propagation helpers (`CallerAuthContext`, `get_caller_auth_context`, `build_backend_auth_headers`).
  - [x] Mounted authenticated stateless Streamable HTTP endpoint at `/mcp` inside `backend/main.py`, sharing FastAPI's single `lifespan` (`init_db` → `run_migrations` → `mcp_server.session_manager.run()` → `engine.dispose()`).
  - [x] Verified zero direct DB access from MCP handlers, RFC 6750 `401` on invalid tokens with zero leakage, official `ClientSession` handshake, concurrent `ContextVar` isolation, and DNS rebinding rejection (`421`).
- **Stage 3B — Exact 8 Mandatory Tools *(Complete & Verified)*:**
  1. `search_restaurants`
  2. `get_menu`
  3. `add_to_cart`
  4. `view_cart`
  5. `preview_order`
  6. `place_order`
  7. `track_order`
  8. `cancel_order`
  - [x] Implemented in `backend/mcp_tools.py` delegating in-process via `httpx2.ASGITransport` with caller JWT propagation (`build_backend_auth_headers()`), zero direct DB access, strict `extra="forbid"` (`additionalProperties: false`) schemas, two-step `> ₹2,000` confirmation gating, sanitized errors, and secret scrubbing.
  - [x] Verified via official MCP SDK client (`streamable_http_client` + `ClientSession`) across all 8 tools and adversarial/security cases in `tests/test_mcp_tools.py`.
- **Stage 3C — Integration, Security & Reliability Hardening *(Complete & Verified)*:**
  - [x] Added `tests/test_mcp_hardening.py` (9 tests) covering concurrent multi-user JWT isolation, `auth_context_var` reset on success/exception, `alg: "none"` / wrong-`typ` / invalid-claim tokens, `Origin`/`Host`/`Content-Type` DNS rebinding checks, path-traversal ID encoding, all 8 injected descriptions wrapped as untrusted, guardrail non-bypass, concurrent `place_order` race (exactly 1 order), stale-quote invalidation (price/tax/fee/address/closed), simulated commit rollback, and conflicting `idempotency_key` rejection.
- **Stage 3D — Documentation, Final Verification & Completion Review *(Complete — Pending Final Review)*:**
  - [x] Updated `README.md`, `ARCHITECTURE.md`, `docs/CHALLENGE_REQUIREMENTS.md`, and `docs/DEVELOPMENT_PLAN.md` to accurately reflect implemented vs. planned scope.
  - [x] Re-verified full `76`-test suite, `py_compile`, secret scan, `.gitignore` rules, exact 8 MCP tool names, and untouched `twiggy_genie_v1/` dataset.

**Next milestone:** **M4 — Genie AI Agent & Prompt-Injection Defense.**
**M4 dependencies:** Completed M1–M3 (FastAPI Commerce API + authenticated `/mcp` Streamable HTTP server with exact 8 tools), plus choosing and configuring an LLM provider (`LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`) for tool-calling orchestration.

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
