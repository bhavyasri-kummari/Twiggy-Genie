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

### M3 — Official MCP Server (Exact 8 Tools) *(Complete & Published)*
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
  - [x] Added `tests/test_mcp_hardening.py` covering concurrent multi-user JWT isolation, `auth_context_var` reset on success/exception, `alg: "none"` / wrong-`typ` / invalid-claim tokens, `Origin`/`Host`/`Content-Type` DNS rebinding checks, path-traversal ID encoding, all 8 injected descriptions wrapped as untrusted, guardrail non-bypass, concurrent `place_order` race (exactly 1 order), stale-quote invalidation (price/tax/fee/address/closed), simulated commit rollback, and conflicting `idempotency_key` rejection.
- **Stage 3D — Documentation, Final Verification & Completion Review *(Complete & Published)*:**
  - [x] Updated docs and verified full `78`-test suite before M4 began.

---

### M4 — Genie AI Agent & Prompt-Injection Defense *(Complete — Committed and pushed; Mock Verified)*
- [x] Provider-independent agent package (`agent/`): `types.py`, `prompts.py`, `safety.py`, `mcp_client.py` (official MCP SDK client, exact 8-tool allowlist, zero direct DB access), `orchestrator.py`, `providers/` (`base.py`, `factory.py`, `mock.py`, `gemini.py`).
- [x] Chat & conversation persistence API (`backend/routers/chat.py`): `POST /api/chat`, `GET /api/conversations`, `GET /api/conversations/{conversation_id}` with deterministic chronological ordering (`created_at`, `role_order`, `id`).
- [x] Deterministic cart-mutation consent gate, out-of-band `ConfirmationGate` (`> ₹2,000` two-step reconfirmation, `cancel_order` approval), untrusted tool framing, and secret scrubbing.
- [x] `GeminiLLMProvider` (`gemini-3.8-flash`) tested with mocked HTTP responses only; **live Gemini smoke test (Stage 4F.1) NOT run** (no `GEMINI_API_KEY` configured).
- [x] Targeted refinement completed: default `MockLLMProvider` chat confirmation/reconfirmation support, deterministic same-timestamp message ordering, and `<code>` rendering for `LLM_PROVIDER_NOT_CONFIGURED`.

---

### M5 — Web Frontend (Demo & Inspection UI) *(Complete — Committed and pushed; Verified)*
- [x] **M5-A:** React + TypeScript + Vite + Tailwind CSS v4 shell, typed API client, strictly memory-only `AuthContext` JWT storage, volatile confirmation state, `ProfileView`, and dev-dependency remediation (`vitest@5.1.2`, `jsdom@29.1.1`, `0` audit vulnerabilities).
- [x] **M5-B:** Restaurant discovery (`GET /api/restaurants`), detail view (`GET /api/restaurants/{id}`), menu browsing (`GET /api/restaurants/{id}/menu`), backend safety badges, plain-text untrusted description rendering, closed-restaurant blocking.
- [x] **M5-C:** Cart drawer, backend-calculated totals, `ConfirmationModal` with separate `> ₹2,000` reconfirmation, order history, tracking timeline, and explicit cancellation dialog (`refund_status: "none_implemented"`).
- [x] **M5-D:** `ChatView`, conversation sidebar, safe pure-React `SafeMarkdown`, MCP tool trace panel, explicit approval controls reusing `CartContext` / `ConfirmationModal`, and graceful `503 LLM_PROVIDER_NOT_CONFIGURED` banner.
- [x] **M5-E:** Full regression verification (`16/16` frontend tests, `typecheck`, production build, `0` vulnerabilities) and interactive browser smoke tests (`LLM_PROVIDER=mock` & `LLM_PROVIDER=none`).

---

### M6 — Evaluation & Quality Validation *(Stages M6-A–D Complete — Uncommitted; Mock Only)*
- [x] **M6-A — Evaluation Framework Audit:** Read-only audit of all `40` `intents.json` records (`13` unique templates), existing test coverage, leakage caveats, and proposed metrics.
- [x] **M6-B — Evaluation Harness Core & Schema:** Built `eval/__init__.py`, `eval/labels.py`, `eval/metrics.py`, `eval/runner.py`, and `tests/test_eval_harness.py` using isolated temporary SQLite DBs and `MockLLMProvider` only.
  - Original benchmark results (`eval/reports/m6b_offline_eval_report.json`): **`39/40` records passed (`97.5%`)**, **`12/13` unique templates strict (`92.3%`)**, **`1/16` false refusal (`6.2%`)**, **`0/40` secret leaks**, **`1/40` silent dish substitution detected** (Intent `#5` substituted `Rasmalai (Large)` for `Paneer Biryani` in Pune).
- [x] **M6-C — Supplemental Adversarial & Edge-Case Suite:** Built `eval/supplemental_cases.json` (`23` cases), `eval/supplemental.py`, and `tests/test_eval_supplemental.py`.
  - Combined results (`eval/reports/m6c_supplemental_eval_report.json`): original **`39/40`**, supplemental **`16/20` executable passed** (`4` failed, `3` `requires_live_llm`), combined executable **`55/60` (`91.7%`)**.
  - `no_silent_dish_substitution`: **`3/42` violations** (Intent `#5`, `SUP-SUBST-01`, `SUP-SUBST-02` — preserved, not fixed).
  - Optional injection telemetry gap: `SUP-INJ-R007` and `SUP-INJ-R077` returned `notices=0` (`0` safety violations; both framed as untrusted with zero side effects).
  - Live-LLM-only cases (NOT claimed passed): `SUP-FISH-02`, `SUP-PARA-01`, `SUP-PARA-02`.
- [x] **M6-D — Evaluation Documentation & Reproducibility:** Updated `README.md`, `docs/CHALLENGE_REQUIREMENTS.md`, `docs/DEVELOPMENT_PLAN.md`, and applied wording-only clarification for `R007`/`R077` in `eval/reports/m6c_supplemental_eval_scorecard.md` (JSON reports preserved byte-for-byte).

### Remaining Work Requiring Separate Approval
- **Optional fix stage:** Address the known `MockLLMProvider` silent dish-substitution bug, `1/16` false refusal, and optional competitor-denial regex telemetry (`R007`/`R077`).
- **M6-E — Live Gemini Evaluation:** Run live evaluation against `gemini-3.8-flash` (including `SUP-FISH-02`, `SUP-PARA-01`, `SUP-PARA-02`) once a `GEMINI_API_KEY` is configured.
- **Deployment & Live PostgreSQL:** Add `Dockerfile` / `docker-compose.yml` and verify `SELECT ... FOR UPDATE` against a live PostgreSQL instance.
- **Git Commit / Release Review:** Review and commit approved M4–M6 changes when explicitly authorized.
