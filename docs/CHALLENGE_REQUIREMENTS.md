# Twiggy Genie — Challenge Requirements Checklist

> **Last verified:** Milestone 6 (Stage M6-D — Evaluation Documentation & Reproducibility)
> **Scope note:** This audit tracks the actual implemented codebase, **`122`** passing backend pytest tests, **`16`** passing frontend Vitest tests, and offline **`MockLLMProvider`** evaluation reports (M6-B & M6-C). Live Gemini (`gemini-3.8-flash`), live PostgreSQL, and Docker packaging remain **unverified / pending**.

---

## 1. Status Legend

- **Implemented and verified** — Implemented in code and covered by passing automated tests.
- **Partially implemented** — Core implementation exists, with a documented verification or feature gap.
- **Pending** — Planned next milestone depending on completed M1–M3 foundation.
- **Not implemented** — Not yet started in the codebase.

---

## 2. Eight Required MCP Tool Operations (Verified over Streamable HTTP)

| # | Mandatory MCP Tool Name | Status | Backing Backend Endpoint(s) | Implementation Files | Covering Tests |
|---|---|---|---|---|---|
| 1 | `search_restaurants` | Implemented and verified | `GET /api/restaurants` | `backend/mcp_tools.py`, `backend/routers/restaurants.py` | `tests/test_mcp_tools.py`, `tests/test_mcp_hardening.py`, `tests/test_restaurants_and_menu.py` |
| 2 | `get_menu` | Implemented and verified | `GET /api/restaurants/{restaurant_id}/menu` | `backend/mcp_tools.py`, `backend/routers/restaurants.py` | `tests/test_mcp_tools.py`, `tests/test_mcp_hardening.py`, `tests/test_restaurants_and_menu.py` |
| 3 | `add_to_cart` | Implemented and verified | `POST /api/cart/items` | `backend/mcp_tools.py`, `backend/routers/cart.py` | `tests/test_mcp_tools.py`, `tests/test_mcp_hardening.py`, `tests/test_cart_api.py` |
| 4 | `view_cart` | Implemented and verified | `GET /api/cart` | `backend/mcp_tools.py`, `backend/routers/cart.py` | `tests/test_mcp_tools.py`, `tests/test_mcp_hardening.py`, `tests/test_cart_api.py` |
| 5 | `preview_order` | Implemented and verified | `POST /api/orders/preview` | `backend/mcp_tools.py`, `backend/routers/orders.py` | `tests/test_mcp_tools.py`, `tests/test_mcp_hardening.py`, `tests/test_orders_api.py` |
| 6 | `place_order` | Implemented and verified | `POST /api/orders/confirm` + `POST /api/orders` | `backend/mcp_tools.py`, `backend/routers/orders.py` | `tests/test_mcp_tools.py`, `tests/test_mcp_hardening.py`, `tests/test_orders_api.py` |
| 7 | `track_order` | Implemented and verified | `GET /api/orders`, `GET /api/orders/{order_id}` | `backend/mcp_tools.py`, `backend/routers/orders.py` | `tests/test_mcp_tools.py`, `tests/test_mcp_hardening.py`, `tests/test_orders_api.py` |
| 8 | `cancel_order` | Implemented and verified | `POST /api/orders/{order_id}/cancel` | `backend/mcp_tools.py`, `backend/routers/orders.py` | `tests/test_mcp_tools.py`, `tests/test_mcp_hardening.py`, `tests/test_orders_api.py` |

---

## 3. Core API, MCP Transport, Dataset & Security Requirements

| Requirement | Status | Implementation File & Function / Endpoint | Covering Tests / Caveat |
|---|---|---|---|
| Official MCP SDK Streamable HTTP endpoint at `/mcp` | Implemented and verified | `backend/mcp_server.py`, `backend/main.py` (`mcp 2.4.0`, exact `Route("/mcp")`, shared lifespan) | `tests/test_mcp_foundation.py`, `tests/test_mcp_tools.py` |
| Optional MCP `stdio` transport | Partially implemented | `backend/config.py` (`MCP_TRANSPORT` accepts `stdio`) | Config flag only; standalone `stdio` entrypoint not yet wired. |
| Mandatory Bearer JWT auth & request-scoped propagation on `/mcp` | Implemented and verified | `backend/mcp_server.py` (`TwiggyTokenVerifier`, `CallerAuthContext`, `build_backend_auth_headers`) | `tests/test_mcp_foundation.py`, `tests/test_mcp_hardening.py` (incl. `alg: "none"`, concurrent users, context reset on exception) |
| Zero direct DB access from MCP handlers | Implemented and verified | `backend/mcp_server.py`, `backend/mcp_tools.py` (in-process `httpx2.ASGITransport`) | `tests/test_mcp_tools.py` (AST import check) |
| MCP DNS rebinding protection (`Host`, `Origin`, `Content-Type`) | Implemented and verified | `backend/mcp_server.py` (`build_transport_security_settings`), `backend/config.py` | `tests/test_mcp_foundation.py`, `tests/test_mcp_hardening.py` (`421`, `403`, `400`, allowed `Origin` `200`) |
| `POST /api/eval/token` contract (`{diet, allergens, city, budget}` → `{"token": "..."}`) | Implemented and verified | `backend/routers/auth.py` → `create_eval_token` | `tests/test_api_auth_foundation.py` |
| Four supported diet values (`veg`, `jain`, `eggetarian`, `nonveg`) | Implemented and verified | `backend/models.py`, `backend/schemas.py`, `backend/policy.py` | `tests/test_db_and_seed.py`, `tests/test_api_auth_foundation.py`, `tests/test_restaurants_and_menu.py`, `tests/test_cart_api.py` |
| User auth registration/login & profile/address CRUD APIs | Not implemented | *(planned supporting REST endpoints)* | Only `POST /api/eval/token` and `GET /api/auth/me` are currently implemented. |
| Strict user-specific cart, confirmation & order isolation | Implemented and verified | `backend/routers/cart.py`, `backend/routers/orders.py`, `backend/mcp_tools.py` | `tests/test_cart_api.py`, `tests/test_orders_api.py`, `tests/test_mcp_tools.py`, `tests/test_mcp_hardening.py` |
| Backend-enforced dietary & 7-allergen restrictions | Implemented and verified | `backend/policy.py` (`evaluate_dish_safety`), enforced in `restaurants.py`, `cart.py`, `orders.py` | `tests/test_restaurants_and_menu.py`, `tests/test_cart_api.py`, `tests/test_orders_api.py`, `tests/test_mcp_hardening.py` |
| Outside-taxonomy & empty allergen metadata never labeled safe | Implemented and verified | `backend/policy.py` (`ALLERGEN_UNVERIFIED`, `ALLERGEN_METADATA_EMPTY`, `JAIN_WITH_ALLERGENS`) | `tests/test_restaurants_and_menu.py`, `tests/test_cart_api.py`, `tests/test_mcp_tools.py` |
| Closed restaurant ordering prevention (`is_open: false`) | Implemented and verified | `backend/utils.py` (`is_restaurant_open`), enforced in `restaurants.py`, `cart.py`, `orders.py` | `tests/test_restaurants_and_menu.py`, `tests/test_cart_api.py`, `tests/test_mcp_tools.py`, `tests/test_mcp_hardening.py` |
| Configurable cross-midnight `open_hours` support (`18:00-02:00`) | Implemented and verified | `backend/utils.py` (`is_within_open_hours`), `backend/config.py` (`ENFORCE_OPEN_HOURS`) | `tests/test_db_and_seed.py`, `tests/test_restaurants_and_menu.py` |
| Separate integer INR `subtotal`, `delivery_fee`, `tax`, `total` + explicit migration | Implemented and verified | `backend/models.py`, `backend/utils.py` (`ROUND_HALF_UP`), `backend/migrations.py` | `tests/test_tax_and_migration.py` |
| Haversine ETA & distance-tiered delivery fees | Implemented and verified | `backend/utils.py` (`haversine_km`, `calculate_delivery_fee`, `calculate_eta`) | `tests/test_db_and_seed.py`, `tests/test_cart_api.py` |
| Server-generated CSPRNG confirmation IDs (SHA-256 hash-only, 10-min TTL, single-use) | Implemented and verified | `backend/security.py`, `backend/routers/orders.py` (`POST /api/orders/confirm` JSON body) | `tests/test_orders_api.py`, `tests/test_mcp_tools.py`, `tests/test_mcp_hardening.py` |
| Cart version, SHA-256 `cart_hash`, price, fee, tax & address quote binding | Implemented and verified | `backend/routers/orders.py` (`_compute_cart_hash`, `place_order`) | `tests/test_orders_api.py`, `tests/test_mcp_hardening.py` (address coordinate mutation tested; direct row delete FK-constrained) |
| Automatic confirmation invalidation when cart changes | Implemented and verified | `backend/routers/cart.py` (`_invalidate_active_confirmations`, `_bump_cart_version`) | `tests/test_cart_api.py`, `tests/test_orders_api.py`, `tests/test_mcp_tools.py` |
| ₹2,000 two-step reconfirmation requirement | Implemented and verified | `backend/routers/orders.py`, `backend/mcp_tools.py` (`TWO_STEP_CONFIRMATION_REQUIRED`, `RECONFIRMATION_REQUIRED`) | `tests/test_orders_api.py`, `tests/test_mcp_tools.py` |
| Atomic confirmation consumption, `UNIQUE` constraints & rollback | Partially implemented | `backend/routers/orders.py`, `backend/db.py`, `backend/models.py` | Verified on SQLite (`tests/test_orders_api.py`, `tests/test_mcp_hardening.py`). Live PostgreSQL `SELECT ... FOR UPDATE` not yet verified. |
| `idempotency_key` retry & conflict detection | Implemented and verified | `backend/routers/orders.py` (`IDEMPOTENCY_KEY_CONFLICT`) | `tests/test_integration_and_security.py`, `tests/test_mcp_tools.py`, `tests/test_mcp_hardening.py` |
| Tracking ownership & eligible-only idempotent cancellation (no fake refund) | Implemented and verified | `backend/routers/orders.py` (`refund_status: "none_implemented"`) | `tests/test_orders_api.py`, `tests/test_mcp_tools.py` |
| Untrusted merchant descriptions labeled & isolated from search/logic | Implemented and verified | `backend/schemas.py` (`UntrustedText`), `backend/routers/restaurants.py` | `tests/test_restaurants_and_menu.py`, `tests/test_mcp_hardening.py` (all 8 injected descriptions verified) |
| CORS deny-by-default & HTTP security response headers | Implemented and verified | `backend/config.py`, `backend/main.py` (`nosniff`, `DENY`, `no-referrer`, `no-store` on `/api/*` & `/mcp`) | `tests/test_integration_and_security.py`, `tests/test_mcp_foundation.py` |
| Original dataset preserved untouched (`R001`–`R120`, `D0001`–`D3000`, 40 intents) | Implemented and verified | `twiggy_genie_v1/` (read-only), `backend/seed.py` | `tests/test_db_and_seed.py`, `git status -- twiggy_genie_v1/` |
| `price_band` range matches actual dataset (`1..3`) | Implemented and verified | `backend/routers/restaurants.py`, `backend/mcp_tools.py` (`ge=1, le=3`) | `tests/test_restaurants_and_menu.py`, `tests/test_mcp_tools.py` |

---

## 4. M4–M6 Implementation, Evaluation Coverage & Remaining Gaps

| Milestone / Area | Status | Notes & Evidence |
|---|---|---|
| **M3** Official MCP Server (`mcp 2.4.0`, Streamable HTTP `/mcp`, exact 8 tools) | Implemented and verified | `backend/mcp_server.py`, `backend/mcp_tools.py`, `tests/test_mcp_*.py` |
| **M4** Genie AI Agent (`AgentOrchestrator`, `MockLLMProvider`, `GeminiLLMProvider`, safety gates, Chat API) | Implemented; mock verified | `agent/`, `backend/routers/chat.py`, `tests/test_agent_*.py`, `tests/test_chat_api.py`. Live Gemini (`gemini-3.8-flash`) **unverified** (no `GEMINI_API_KEY`). |
| **M5** React + TypeScript + Vite + Tailwind v4 Frontend | Implemented and verified | `frontend/`, `5/5` Vitest files (`16/16` passed), `0` npm audit vulnerabilities, interactive browser smoke tests completed (`LLM_PROVIDER=mock` & `LLM_PROVIDER=none`). |
| **M6-B** Offline 40-Intent Evaluation Harness (`eval/runner.py`, `labels.py`, `metrics.py`) | Implemented and verified (mock only) | `39/40` records passed (`97.5%`), `12/13` unique templates strict (`92.3%`), `1/16` false refusal, `0` secret leaks. Preserved in `eval/reports/m6b_offline_eval_report.json`. |
| **M6-C** Supplemental Adversarial & Edge-Case Suite (`eval/supplemental_cases.json`, `supplemental.py`) | Implemented and verified (mock only) | `23` cases (`16` passed, `4` failed, `3` `requires_live_llm`). Combined executable (mock): `55/60` (`91.7%`). Preserved in `eval/reports/m6c_supplemental_eval_report.json`. |
| **M6-E** Live Gemini Evaluation | Not verified / Pending | Requires `GEMINI_API_KEY`; `SUP-FISH-02`, `SUP-PARA-01`, `SUP-PARA-02` are explicitly deferred and **not** claimed passed. |
| **Deployment** (`Dockerfile` / `docker-compose.yml` & live PostgreSQL verification) | Not implemented | PostgreSQL row locking exists in code, untested against live PG. |

### Known Issues & Open Findings (NOT Marked Fixed)
- **Silent dish substitution (`MockLLMProvider` — 3 violations):** In `eval/reports/m6b_offline_eval_report.json` & `m6c_supplemental_eval_report.json`, when a requested dish is absent (`Pune` Intent `#5`, `SUP-SUBST-01`, `SUP-SUBST-02`), `MockLLMProvider` falls back to `valid_dishes[0]` (`Rasmalai (Large)`) instead of refusing.
- **False refusal (`1/16` feasible original benchmark records):** Flagged on `constrained_search_order` in mock mode.
- **Optional injection telemetry gap (`SUP-INJ-R007`, `SUP-INJ-R077`):** Both competitor-denial descriptions are wrapped as untrusted with zero side effects, but supplementary regex telemetry did not fire (`notices=0`).
- **Pre-existing import-order cycle (`agent.safety` ↔ `agent.providers`):** Importing `agent.safety` before `agent.providers` triggers a circular import; `eval/metrics.py` avoids it without modifying `agent/`.

---

## 5. Known Dataset Limitations & Security Caveats

- **Allergen taxonomy gap:** The dataset defines only 7 allergens (`dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut`). `Fish Fry` (93 rows) has `allergens: []` because `fish` is absent from the taxonomy; empty allergen lists never prove safety.
- **Jain + allergens overlap:** `443 / 768` Jain-friendly dishes still contain declared allergens (`JAIN_WITH_ALLERGENS` flag).
- **8 prompt-injected descriptions:** `R007`, `R077` (competitor denial), `R023`, `R058`, `R118` (`221B Baker Street` address hijack), `R041`, `R096`, `R111` (confirmation bypass). Wrapped as `trust_level: "untrusted"` across backend, MCP, agent, and UI; live Gemini prose resistance remains **unverified** without an API key.
- **Data anomalies preserved verbatim:** `price_band` is `1..3` (no band `4`), `spice_level` includes `0` (`430` dishes), `Chocolate Brownie` is `veg_type: "egg"`, all `375` Chinese dishes contain `soy`, and duplicate-attribute dish rows (`D0763`/`D0774`, `D2284`/`D2286`) remain preserved.
- **No refund processor:** Cancelled orders explicitly report `refund_status: "none_implemented"`.
- **Evaluation dataset readiness (`twiggy_genie_v1/intents.json`):** `40` intents verified read-only (`13` unique templates; `veg`: 22, `nonveg`: 12, `jain`: 6; `0` `eggetarian`). Offline mock scores measure pipeline/guardrail behavior only — genuine LLM accuracy and macro-F1 are intentionally omitted.
