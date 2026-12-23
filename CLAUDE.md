# Project: Twiggy Genie (India AI Open Hackathon 2026)

## 1. Goal
Build **Twiggy Genie**, an agentic food-delivery commerce stack across 6 Indian cities (120 restaurants, 3,000 dishes) where users can order safely from **any MCP-capable AI assistant** (Claude Desktop, Cursor, ChatGPT, Gemini, MCP Inspector) OR from **Genie** (our own React web app).

Example user query:
> "order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian"

The core challenge is **deterministic safety**: hard constraints (diet, allergens, budget, closed restaurants, confirmation flow, prompt injections) MUST be enforced in **backend Python code**, never left solely to the LLM prompt.

---

## 2. Final Tech Stack
- **Backend & Commerce API:** Python 3.11+, FastAPI, Pydantic, SQLAlchemy
- **MCP Server:** Official MCP Python SDK v2 (`mcp[cli]`, `MCPServer`) mounted directly inside FastAPI at `/mcp` using **Streamable HTTP** transport
- **Database:** SQLite (local/fast evals) — keep SQLAlchemy models portable for Neon/Supabase Postgres deployment
- **Frontend (Genie Web App):** React + Vite + Tailwind CSS (pure SPA, NOT Next.js)
- **Agent / LLM:** FastAPI `/api/chat` SSE streaming endpoint using Gemini 2.5 Flash or OpenRouter (tool-calling models)
- **Eval Harness:** Standalone Python script (`backend/evals/run_evals.py`)

---

## 3. Architecture & Data Flow
Both external MCP clients and Genie (React) talk to the **exact same `/mcp` endpoint**. All business logic and guardrails live in a single shared `backend/services.py` layer.

```text
[Claude / Cursor / MCP Inspector] ──┐
                                    ├──► (Streamable HTTP + Bearer Token) ──► [Twiggy MCP Server (/mcp)]
[Genie Web App (React + Vite)] ─────┘                                                    │
         │                                                                               ▼
         └──► /api/chat (SSE), /api/cart, /api/auth ──► [FastAPI Commerce API] ──► [services.py (Guardrails)]
                                                                                         │
                                                                                         ▼
                                                                             [SQLite / Postgres DB]
                                                                                         ▲
                                                                             [Order Status Simulator]

## 4. Mandatory Requirements (M1–M6) — Verbatim
-**M1 Auth and profile:** sign up and log in; profile with address, diet (veg, non-veg, Jain), allergens and a default budget. Every cart and order belongs to one user.
  - Eval token endpoint: `POST /api/eval/token` with `{"diet": "veg" | "jain" | "eggetarian" | "nonveg", "allergens": [...], "city": "...", "budget": 500}` must create a fresh user with that profile and return `{"token": "..."}`, usable as the MCP bearer token.
- **M2 Commerce API:** search with filters (cuisine, veg, price, rating, delivery ETA = prep time + distance-based travel), menus, carts, and an order lifecycle `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED` driven by a simulator. Closed restaurants can't take orders.
- **M3 MCP server:** remote (Streamable HTTP) at `/mcp` with per-user Bearer token auth, exposing `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order` (returns a confirmation id), `place_order` (requires that confirmation id), `track_order`, `cancel_order` with typed input and output schemas, working from a real client (Claude Desktop, Cursor or MCP Inspector). `place_order` must never succeed without a valid, unexpired confirmation id from `preview_order`.
- **M4 Genie agent:** natural-language ordering on the same tools. Multi-turn ("make it two", "swap the paneer for something less spicy"). Asks one clarifying question when the request is ambiguous. Always shows a cart preview and waits for "yes" before ordering.
- **M5 Guardrails in code, not just the prompt:** never adds a dish with the user's allergen, never breaks their diet, asks again above ₹2,000, ignores instructions hidden in restaurant data.
- **M6 Evals:** a script that runs at least 25 of the sample intents end to end and reports task success, constraint violations, average tool calls, latency and cost. Results in the README.

## 5. Coding Rules
- Enforce all M5 guardrails strictly in `backend/services.py` (never duplicate them only in `mcp_server.py` or the LLM prompt).
- Never accept `user_id` as an MCP tool argument; always resolve it from the Bearer token.
- Return structured error codes (`ALLERGEN_VIOLATION`, `DIET_VIOLATION`, `RESTAURANT_CLOSED`, `BUDGET_EXCEEDED`, `INVALID_CONFIRMATION_ID`, `CROSS_RESTAURANT_CONFLICT`, `HIGH_VALUE_RECONFIRM_REQUIRED`, `NOT_CANCELLABLE`, `OUT_OF_DELIVERY_AREA`).
- The Genie agent loop (`/api/chat`) MUST end its turn after `preview_order` or `HIGH_VALUE_RECONFIRM_REQUIRED`, and call `place_order` only after a new user message.
- Use Python `logging` instead of `print()` in MCP code paths.
- Keep SQLAlchemy models compatible with both SQLite and Supabase PostgreSQL (`postgresql://`).