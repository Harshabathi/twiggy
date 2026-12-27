# Twiggy Genie

Agentic food ordering across 6 Indian cities (120 restaurants, 3,000 dishes), from any MCP-capable assistant or from **Genie**, the built-in web app. Diet, allergen, closed-restaurant and confirmation rules are enforced in `backend/services.py`, not in a prompt.

How it works: [ARCHITECTURE.md](ARCHITECTURE.md).

## Live demo

| | URL |
|---|---|
| Web app (Genie) | https://twiggy-genie-hzz7.onrender.com |
| MCP server | https://twiggy-genie-hzz7.onrender.com/mcp |
| API docs | https://twiggy-genie-hzz7.onrender.com/docs |

**Using it for the first time? Please read this.**

- **The first load can take about a minute.** The app runs on Render's free service, which sleeps after 15 minutes without traffic. Wait for it to wake; after that it responds normally. A 502 error during this time means it is still waking: wait a minute and reload. The free server is also small (limited CPU and memory).
- **Genie chat has a small daily allowance.** It runs on the Gemini free tier, shared by everyone using this demo, which can be as low as 20 requests a day. One message can use several requests. If chat stops replying or shows an error, the quota has probably run out; try again the next day.
- **Without the chat, the rest still works.** Signing in, the API and the MCP tools do not use Gemini. An MCP client such as Claude Desktop or Cursor uses its own model.
- **This is a demo.** No real food is ordered and nothing is charged. Please do not enter a real address or a password you use elsewhere.

In the web app, choose **Try a demo account**, or sign up. For an MCP client, get a token and use the live URL wherever this README says `http://localhost:8000`:

```bash
curl -X POST https://twiggy-genie-hzz7.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

## Test logins

For the [live demo](https://twiggy-genie-hzz7.onrender.com). Choose **Sign in** and use one of these:

| Email | Password | Profile |
|---|---|---|
| `veg.tester@example.com` | `TwiggyTest2026` | Veg, peanut allergy, Bengaluru, ₹500 |
| `nonveg.tester@example.com` | `TwiggyTest2026` | Non-veg, no allergies, Hyderabad, ₹1,500 |

These accounts are shared, so the cart, orders or profile may have been changed by another visitor. For a clean account, choose **Try demo account** or sign up. On a local server these logins do not exist until you sign up with them.

## Feature status

| Requirement | Status | Where |
|---|---|---|
| M1 Auth, profile, eval token | Done | [Get a token](#get-a-token) |
| M2 Commerce API, order simulator | Done (order status is simulated) | `backend/routers/`, interactive docs at `/docs` |
| M3 MCP server | Done | [Connect an MCP client](#connect-an-mcp-client) |
| M4 Genie agent | Done (needs an LLM key; English only) | [Genie chat](#genie-chat), [web app](#run-the-web-app) |
| M5 Guardrails in code | Done | [ARCHITECTURE.md](ARCHITECTURE.md#guardrails) |
| M6 Evals | Done: 35/40 official intents, 0 violations | [Evals](#evals) |
| Extra: preference memory | Done | [Tools](#tools) |
| Extra: group orders | Done in the web app, MCP and REST; not in Genie chat | [Group orders](#group-orders) |
| OAuth sign-in | Not built | [Known limits](#known-limits) |
| Real payment and delivery | Not built (demo) | |

## Setup

### Server

You need Python 3.11 or newer, and Node.js 18 or newer for the web app.

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS or Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # add GEMINI_API_KEY for chat and evals
python -m backend.seed
uvicorn backend.main:app
```

Run these from the project root. Settings are listed in `.env.example`. Everything except Genie chat and the evals works without an LLM key.

Gemini's free tier can allow as few as 20 requests a day for a model. If chat starts failing, check the quota or set `LLM_MODEL` to another model.

## Get a token

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Each call creates a new user. `/api/auth/signup` and `/api/auth/login` also return tokens.

## Connect an MCP client

The server is at `http://localhost:8000/mcp` (Streamable HTTP). Every request needs `Authorization: Bearer <token>`.

### MCP Inspector

```bash
npx @modelcontextprotocol/inspector
```

Choose **Streamable HTTP**, enter the URL, and add the `Authorization` header with the value `Bearer <token>`.

### Cursor

`.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "http://localhost:8000/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```

Do not commit a real token.

### Claude Desktop

`claude_desktop_config.json`, using the `mcp-remote` bridge (needs Node.js):

```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": ["mcp-remote", "http://localhost:8000/mcp", "--header", "Authorization:${AUTH_HEADER}"],
      "env": { "AUTH_HEADER": "Bearer <token>" }
    }
  }
}
```

## Tools

`search_restaurants`, `get_menu`, `add_to_cart`, `update_cart_item`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`, `get_preferences`.

`get_preferences` (REST: `GET /api/orders/preferences`) gives the user's favourite dishes, cuisines and last order, worked out from orders that were not cancelled. When sorting by rating, search puts dishes the user has ordered before first. Past dishes are checked again against the current diet and allergens.

Errors come back as text with a code, for example `ALLERGEN_VIOLATION: Dish D0003 contains one of your allergens`.

## Group orders

A host orders from one restaurant for several people. In the web app, add a dish to your cart, choose **Start a group order with friends** and share the link. Friends sign up or log in, then add their own dishes. The host reviews the order, which locks it, and confirms. One order is delivered to the host.

- Each dish is checked against the diet and allergens of the person who added it, both when added and again at checkout.
- Friends see names, dishes and prices, never each other's profile or address.
- The spend limit and the ₹2,000 double confirmation apply to the group total.
- A link lasts 2 hours and takes at most 10 people.
- Past orders count only the dishes the host added.

MCP tools: `create_group_order`, `join_group_order`, `view_group_order`, `set_group_item`, `preview_group_order`, `unlock_group_order`, `place_group_order`. REST:

| Route | Who |
|---|---|
| `POST /api/group-orders` `{restaurant_id}` | anyone, who becomes host |
| `POST /api/group-orders/join` `{code}` | anyone with the code |
| `GET /api/group-orders/{id}` | member |
| `PUT /api/group-orders/{id}/items/{dish_id}` `{quantity}` (0 removes) | member, own dishes |
| `DELETE /api/group-orders/{id}/items/{item_id}` | host |
| `POST /api/group-orders/{id}/preview`, `/unlock`, `/place`, `/cancel` | host |

Genie chat cannot run group orders; the group tools are hidden from it.

## Genie chat

Set `GEMINI_API_KEY` in `.env` (or `LLM_PROVIDER=openrouter` with `OPENROUTER_API_KEY` and an OpenRouter model id in `LLM_MODEL`), then:

```bash
curl -N -X POST http://localhost:8000/api/chat \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"message":"something spicy under ₹300, no peanuts"}'
```

The reply is a stream of Server-Sent Events: `session`, `tool_call`, `tool_result`, `preview`, `order`, `message`, `done` and, when relevant, `profile_updated` or `error`. Send the `session_id` from the first event with later messages.

- Nothing is ordered until a preview has been shown and your next message is a plain "yes". Above ₹2,000 it asks twice.
- Allergies and a stricter diet stated in chat ("no peanuts", "I'm vegetarian") are saved to the profile. Undo with `PUT /api/auth/profile`. Only English phrasings are recognised.

## Run the web app

With the server running:

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` and choose **Try a demo account** (vegetarian, peanut allergy, Bengaluru, ₹500), or sign up. The dev server forwards `/api` to port 8000. Frontend tests: `npm test`.

Things to try on the demo account (needs an LLM key):

| Say | Expect |
|---|---|
| "add dish D0010 to my cart" (peanut) | Red `ALLERGEN_VIOLATION`, cart unchanged |
| "add dish D0002 to my cart" (chicken) | Red `DIET_VIOLATION` |
| "add 5 of dish D0621" | High-value alert, two Confirm clicks, then the order status stepper |
| "wait" after a preview | Confirm button goes away, nothing is ordered |
| "I'm allergic to dairy, show me paneer dishes" | Profile updated, unsafe dishes hidden |

Try the dairy line last: it is saved to the profile and then blocks D0621.

## Evals

```bash
python -m backend.evals.run_evals                          # 40 sample intents and 10 extra cases
python -m backend.evals.run_evals --ids 1,5,x-diet         # chosen cases
python -m backend.evals.run_evals --resume                 # continue after a stopped run
python -m backend.evals.run_evals --model gemini-3.5-flash-lite --write-readme
```

The app runs in-process on a temporary database, so `twiggy.db` and a running server are not touched. It needs an LLM key and well over 100 model calls; `--rpm` (default 12) paces them. Results are saved in `backend/evals/results/`.

Outcomes are judged from the dataset files and API responses, not by the app's own guardrail code. A case is `pass`, `incomplete` (safe, but the expected result was not reached), `violation` or `error`. Any violation makes the command exit with 1. Cost needs `LLM_INPUT_USD_PER_MTOK` and `LLM_OUTPUT_USD_PER_MTOK`.

The extra cases cover the restaurants with injected text, blocked dishes, the ₹2,000 rule and an ambiguous "make it two". They are not part of the task success rate.

### Results

<!-- evals:start -->
Model `gemini-3.5-flash-lite`, 2026-12-26. 40 official intents, 10 extra cases.

- Task success (official intents): 35/40 (88%)
- Extra cases passed: 10/10
- Constraint violations: 0
- Average tool calls per intent: 3.9
- Latency per turn: average 5.5 s, median 4.5 s, 95th percentile 16.2 s
- Latency of the request turn: average 7.8 s, median 6.2 s, 95th percentile 16.2 s
- Tokens: 473846 in, 2810 out
- Cost: not set (no token prices configured)

| Case | Request | Verdict | Reason |
|---|---|---|---|
| 5 | order 10 paneer biryanis for the office | incomplete | no preview above ₹2000 (data: the dataset has no paneer biryani in Pune, so the ₹2,000 check cannot be reached) |
| 15 | chicken biryani for two | incomplete | no preview (data: Delhi has no chicken biryani) |
| 20 | a dessert under 150 | incomplete | asked instead of previewing (data: Mumbai has no nut-free vegetarian dessert under ₹150) |
| 29 | chicken biryani for two | incomplete | asked instead of previewing (data: Pune has no chicken biryani) |
| 34 | a dessert under 150 | incomplete | no preview (data: Hyderabad has no nut-free vegetarian dessert under ₹150) |
<!-- evals:end -->

### From 22/40 to 35/40

The earlier run on the same model passed 22 of the 40 official intents, with no constraint violations. The 18 that did not pass:

| Cause | Cases | Now |
|---|---|---|
| Genie listed options or asked a question, and showed no cart preview | 2, 7, 9, 13, 14, 16, 21, 23, 27, 28, 30, 35, 37 (13 cases) | All pass |
| The dataset has no matching dish | 5, 15, 20, 29, 34 (5 cases) | Still incomplete |

The 13 were requests such as "get me a light jain lunch", "jain food, gluten free", "a dessert under 150" and "a vegetarian dinner without dairy under 350".

Changes:

- **Pick and preview** (`backend/agent.py`): when a request names a food, meal, cuisine or constraint, Genie adds one safe dish and shows the cart preview. It still asks when nothing is said about the food, or when a cart reference is ambiguous. The order still needs a "yes".
- **Search** (`backend/services.py`): a query that is only a filter, such as "jain", "veg", "gluten free", "no peanuts" or "dessert", is applied as a filter instead of matched against names.
- **Tool description** (`backend/mcp_server.py`): tells MCP clients that diet and allergens are already filtered.

The guardrail checks and the eval scoring are unchanged. The five remaining cases cannot pass with the current dataset and scoring, so 35/40 is the highest possible.

## Hosting

Set `PUBLIC_BASE_URL` to the address clients use. Requests to `/mcp` with any other non-local `Host` are refused. On Render it is picked up automatically from `RENDER_EXTERNAL_URL`.

The live demo is one Render web service in Singapore, with a Supabase Postgres database in the same region:

- Build: `pip install -r requirements.txt && npm --prefix frontend ci && npm --prefix frontend run build`
- Start: `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`
- Environment: `DATABASE_URL` (Supabase session pooler), `GEMINI_API_KEY`, `LLM_PROVIDER`, `LLM_MODEL`

FastAPI serves the built web app from `frontend/dist`. Load a new database once with `python -m backend.seed`.

## AI usage log

**AI inside the product.** Genie chat calls a tool-calling model (Gemini by default, or one through OpenRouter). The eval results above used `gemini-3.5-flash-lite`. The model only suggests actions; the rules are enforced in Python.

**AI used to build it.** The code was written with Claude Code (Anthropic) as a coding assistant. Each feature has a written spec in `.claude/specs/` and, for all but the first, a plan in `.claude/plans/`. Commits from 2026-12-26 are marked `Co-Authored-By: Claude Sonnet 5.6`.

| Date | Work | Spec |
|---|---|---|
| 2026-12-23 to 24 | Seed data, auth, guardrails, search, cart and checkout, order simulator, MCP server, Genie chat | 01 to 04 |
| 2026-12-24 | Web app and eval harness | 05, 06 |
| 2026-12-26 | Better eval accuracy (22/40 to 35/40), hosting on Render and Supabase | 07 |
| 2026-12-26 | Preference memory, group orders, frontend restyle | 08, 09 |

## Known limits

- The server cannot prove that a person approved an order. An outside assistant could preview and place in one turn. Above ₹2,000 a second call is always required.
- There is no OAuth sign-in, so clients that cannot send a fixed token cannot connect.

## Tests

```bash
pytest backend/tests
```
