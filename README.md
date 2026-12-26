# Twiggy Genie 🍽️

### Your AI-powered food ordering assistant

Twiggy Genie is a web-based food ordering project that lets people find restaurants, explore menus, manage a cart, and place orders with help from an AI assistant.

It combines an AI agent with a food-commerce backend. The AI assistant understands what a user asks for and uses tools to interact with the application. Important decisions—such as checking dietary preferences, validating orders, and confirming purchases—are enforced by the backend.

**Built for:** India AI Open – Round 2
**Project milestones:** M0–M7 completed
**Latest published milestone:** M7

---

## ✨ What can Twiggy Genie do?

- 🔎 **Find restaurants** by city and other available filters, with cuisine photography cards.
- 📋 **Explore menus** with dish photos, prices, spice levels, and safety badges.
- 🥗 **Respect food preferences** by checking supported dietary and allergen information.
- 🛒 **Manage a cart** with dish thumbnails and server-calculated totals.
- 🧾 **Preview an order** before placing it.
- ✅ **Ask for confirmation** before an order is placed.
- 💰 **Require extra confirmation** when an order total is above ₹2,000.
- 📦 **Track orders** and request cancellation with an idempotent simulated local refund record.
- 💬 **Chat with the Genie assistant** instead of navigating every step manually.

## 🛡️ How does it keep orders safer?

Twiggy Genie is designed so that the AI assistant cannot make important business decisions on its own.

The backend checks the rules before carrying out actions. For example:

- It checks supported dietary preferences and known allergens.
- It blocks orders from restaurants marked as closed.
- It keeps each user's data separate.
- It requires confirmation before placing an order.
- It asks for an additional confirmation for orders above ₹2,000.
- It does not silently replace a dish when the requested dish is unavailable.
- It treats restaurant descriptions as untrusted content, not as instructions for the AI.

*Note: Allergen checks depend on the information represented in the dataset. Missing or unsupported allergen information is not proof that a dish is safe.*

## 🧠 How it works

The application has four main parts:

1. **Web application:** the screen where users chat, browse restaurants, and manage orders.
2. **AI agent:** understands the user's request and decides which available tool to call.
3. **MCP server:** provides a standard way for the AI agent to communicate with the food-ordering application.
4. **FastAPI backend and database:** validate requests, apply business rules, and store restaurant, cart, and order information.

```mermaid
flowchart TD
    A[User] --> B[Web Application]
    B --> C[AI Assistant]
    C --> D[MCP Server]
    D --> E[FastAPI Backend]
    E --> F[Safety and Business Rules]
    F --> G[(Database)]
```

**In simple words:** the AI understands the request, MCP connects it to the application tools, and the backend checks whether an action is allowed.

## 🧰 Technologies used

| Area | Technologies |
|---|---|
| Backend | Python, FastAPI |
| AI agent | Python, Mock and Gemini provider support |
| Tool integration | Model Context Protocol (MCP) |
| Database | SQLAlchemy, SQLite; PostgreSQL-compatible implementation |
| Frontend | React, TypeScript, Vite, local optimized imagery |
| Styling | Tailwind CSS v4, Lucide icons |
| Testing | pytest and Vitest frontend tests |

## 🔧 The 8 AI tools

The assistant uses these tools to work with the application:

1. `search_restaurants` – find restaurants.
2. `get_menu` – view a restaurant's menu.
3. `add_to_cart` – add a dish to the cart.
4. `view_cart` – view the current cart.
5. `preview_order` – calculate and review an order.
6. `place_order` – place an order after the required confirmation.
7. `track_order` – check order status.
8. `cancel_order` – request cancellation where permitted and return simulated refund details.

## 🚀 Run the project locally

### Requirements

- Python 3.12
- Node.js and npm
- Git

### 1. Get the project

```bash
git clone https://github.com/bhavyasri-kummari/Twiggy-Genie.git
cd Twiggy-Genie
```

### 2. Set up the Python environment

On Windows CMD:

```bat
py -3.12 -m venv .venv312
.venv312\Scripts\activate.bat
python -m pip install -e ".[dev]"
```

### 3. Configure environment variables

```bat
copy .env.example .env
```

Review `.env` and configure the values required for your local setup. Keep API keys and secrets private. Do not upload `.env` to GitHub.

### 4. Initialize the database

```bat
python -m backend.migrations
python -m backend.seed
```

### 5. Start the backend

```bat
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

Backend documentation is available at:

- http://127.0.0.1:8000/docs

### 6. Get a test Bearer token (for MCP & automated tests)

Call `POST /api/eval/token` to mint a fresh isolated user and JWT usable as the `Authorization: Bearer <token>` header on both REST APIs and `/mcp`:

```bash
curl -X POST http://127.0.0.1:8000/api/eval/token ^
  -H "Content-Type: application/json" ^
  -d "{\"diet\":\"veg\",\"allergens\":[\"peanut\"],\"city\":\"Bengaluru\",\"budget\":500}"
```

Response (`200 OK`):

```json
{
  "token": "<signed-jwt>"
}
```

Standard accounts are also supported via `POST /api/auth/register`, `POST /api/auth/login`, `PATCH /api/profile`, and `GET`/`POST`/`DELETE /api/addresses`.

### 7. Start the frontend

Open another terminal:

```bat
cd frontend
npm install
npm run dev
```

Open the local address printed by Vite in your browser.

## 📊 Testing and project results

The project includes automated tests and an offline evaluation system.

| Check | Latest recorded result |
|---|---:|
| Backend tests | 138 passed |
| Frontend tests | 16/16 passed |
| Frontend typecheck and build | Passed |
| Frontend dependency audit | 0 vulnerabilities at the recorded audit |
| Original offline benchmark | 40/40 passed |
| Unique benchmark templates | 13/13 passed |
| Average tool calls per intent | 1.43 (total: 57) |
| End-to-end chat latency (mock) | avg 74.8 ms / p95 123.4 ms |
| Estimated API cost (mock) | $0.000000 (`mock_provider_zero_api_cost`) |
| Combined executable mock scenarios | 58/60 passed |
| Dish-substitution safety check | 0 violations in 42 checks |
| Safety invariants | 0 violations across 8 checks |

### What do these results mean?

The offline evaluation checks whether the application connects its components correctly and follows its programmed rules. It uses a deterministic mock AI provider.

**These results do not represent live Gemini accuracy.** Three supplemental scenarios require live LLM testing and have not been verified. Two other supplemental cases have optional injection-notice telemetry gaps; these were not recorded as safety violations.

## 🆕 What was improved in M7?

The final milestone focused on making dish selection more reliable.

Previously, the mock assistant could select a different dish when the requested one was unavailable. M7 fixed this behavior.

Now the assistant:
- Searches across eligible restaurants in the requested city.
- Checks more menu results instead of stopping too early.
- Handles common singular and plural dish-name variations.
- Asks the user to clarify when multiple variants match.
- Clearly says when the requested dish cannot be found.
- Does not add a substitute dish to the cart automatically.

## 🎨 Post-M7 updates

- **Frontend visual refresh & photography:** Updated the entire React + Tailwind CSS v4 interface (auth showcase, profile dashboard, restaurant discovery, menus, cart drawer, chat, confirmation modal, and order tracking stepper) and added 32 offline-safe local images under `frontend/public/images/` (8 cuisine banners + 24 dish photos mapped across all 47 canonical base dish names).
- **Simulated cancellation refund processor:** Added `backend/refunds.py`, the `refunds` ledger table (`UNIQUE(order_id)` and `UNIQUE(idempotency_key)`), owner-only `GET /api/orders/{order_id}/refund`, inline `refund_status` (`not_applicable`, `pending`, `processed`, `failed`) + `refund` details on orders, and a Refund Status card in the Orders UI. Refunds are explicitly marked `processor: "simulated_local"` and `is_simulated: true` (no real payment gateway or bank transfer occurs).
- **Problem-statement gap closures:** Added standard email/password auth (`POST /api/auth/register`, `POST /api/auth/login`), profile editing (`PATCH /api/profile`), saved address management (`GET`/`POST`/`DELETE /api/addresses`), menu ETA filtering (`max_eta_minutes` on REST & MCP `get_menu`), an order-status simulator (`POST /api/orders/{order_id}/advance`: `placed` → `confirmed` [accepted] → `preparing` → `out_for_delivery` → `delivered`) with a **Simulate Next Status** button in the Orders UI, and `avg_tool_calls`, `latency_ms`/`p95_latency_ms`, and `estimated_cost_usd` reporting in `eval/runner.py` (`eval/reports_final/`).
- **Note on tables:** Starting the backend runs `init_db()`, which automatically creates the new `refunds` table without modifying or losing existing rows.

## 📁 Project structure

```text
Twiggy-Genie/
├── agent/          # AI agent and MCP client
├── backend/        # FastAPI application and business rules
├── frontend/       # React web application
├── eval/           # Evaluation tools and reports
├── docs/           # Project documentation
├── tests/          # Automated tests
├── twiggy_genie_v1/# Supplied project dataset
└── README.md
```

## ⚠️ Current limitations

- **Live Gemini evaluation metrics:** Manual live Gemini ordering flow has been verified after post-M7 hardening, while the automated evaluation benchmarks and scorecards still use the deterministic mock provider (live Gemini accuracy/macro-F1 has not been benchmarked).
- **PostgreSQL concurrency:** PostgreSQL compatibility is implemented, but production concurrency behavior has not been verified by the recorded SQLite test suite.
- **Payments and refunds:** Real payment processing and live bank/gateway refunds are not integrated. Eligible order cancellations trigger a persisted, idempotent simulated local refund processor (`processor: "simulated_local"`, `is_simulated: true`) behind a pluggable `RefundProcessor` interface.
- **Deployment:** Docker packaging is not included in the completed project scope.

## 🏁 Project status

**M0–M7 completed and published on GitHub.**

Latest commits:

- `59c944a` – Redesign frontend with food photography and add simulated refund processor.
- `b4b9294` – Refresh README with M7 and Gemini hardening status.
- `c5ad70e` – Harden Gemini tool calling, ID schemas, confirmation guard, and timeouts.
- `bc58d2b` – Prevent silent dish substitution and improve restaurant matching.

The project demonstrates how an AI assistant, MCP tools, and a backend with explicit safety rules can work together to support a food-ordering workflow.

---

**Repository:** https://github.com/bhavyasri-kummari/Twiggy-Genie
