# Spec: Evals Accuracy

## Overview
Raises eval task success (**M6**) by making Genie (**M4**) reach a cart preview instead of listing options when the request already says enough. Two live runs on `gemini-3.5-flash-lite` gave 22/40 with no constraint violations, with the same 18 non-passes: in 13, Genie listed options or asked and showed no preview; in 5, the dataset has no matching dish. The most the current scoring allows is therefore **35/40**. A second, smaller change stops searches such as `query="jain"` from finding nothing. It comes now because the evals (06) can measure the effect.

## Depends on
- 02c Search and Menu Service.
- 03b MCP Server.
- 04 Genie SSE.
- 06 Evals.

## Endpoints & MCP Tools
No new endpoints or MCP tools. `search_restaurants` keeps its arguments and output; only how some `query` values are read changes, and its description says so.

## Database changes
No database changes (checked against `backend/models.py`).

## Frontend components
No frontend changes.

## Behaviour

### 1. Pick and preview (`SYSTEM_PROMPT` in `backend/agent.py`)
| The message | Genie |
|---|---|
| Names a food, meal or cuisine, or gives constraints (price, time, spice, diet): "jain food, gluten free", "a dessert under 150" | Searches, adds **one** safe dish (the highest rated that fits, quantity 1 unless stated), calls `preview_order`, and says it can be swapped |
| Gives nothing about the food: "I'm hungry", "something nice" | Asks one question |
| Is ambiguous about the cart: "make it two" with two items or none | Asks one question |
| Names a dish that is not found or is not safe | Says so, offers alternatives, adds nothing |
| Would need the cart from another restaurant emptied | Asks first |

- A stated price limit goes to the search as `max_price` and to the preview as `max_total`.
- "lunch" and "dinner" mean a main dish, and are never a `query`.
- The prompt stays a constant: no restaurant or user data, and no text from the eval intents.
- Nothing about ordering changes. The order still needs a preview and a "yes".

### 2. Forgiving search (`search_restaurants` in `backend/services.py`)
When the whole `query` is one of these words or phrases, read it as a filter. It must never widen what the user may be shown.

| `query` | Read as |
|---|---|
| "jain", when the profile diet is `jain` | no query |
| "veg", "vegetarian" | `veg_only=true`, no query |
| "eggetarian", when the profile diet is `eggetarian` | no query |
| "`<allergen>` free" or "no `<allergen>`", when that allergen is in the profile | no query |
| "dessert", "desserts", when no `cuisine` is given | `cuisine="Desserts"`, no query |

Anything else is searched as a name, as now, including "veg biryani" and "jain" from a non-Jain profile. When the query is dropped, `matched_by` is `null`.

**Limit:** "dessert" finds dishes at dessert restaurants only, not sweets on other menus.

## Files to change
- `backend/agent.py` — the "Clarification" and "Search" parts of `SYSTEM_PROMPT`.
- `backend/services.py` — the query reading above.
- `backend/mcp_server.py` — `search_restaurants` description: `query` matches names, and diet and allergens are already filtered.
- `backend/tests/test_search.py` — the table above, including the cases that must not change.
- `README.md` — the results block, written by the eval run.

## Files to create
No new files.

## New dependencies
No new dependencies.

## Guardrails & Rules for implementation
- All business logic and M5 guardrails live strictly in `backend/services.py` (never duplicated in `mcp_server.py` or `/api/chat`). The prompt decides only what Genie offers.
- Never accept `user_id` as an MCP tool argument — always resolve it from the Bearer token.
- Structured error codes are unchanged (`ALLERGEN_VIOLATION`, `DIET_VIOLATION`, `RESTAURANT_CLOSED`, `BUDGET_EXCEEDED`, `INVALID_CONFIRMATION_ID`, `CROSS_RESTAURANT_CONFLICT`, `HIGH_VALUE_RECONFIRM_REQUIRED`, `NOT_CANCELLABLE`, `OUT_OF_DELIVERY_AREA`).
- Keep SQLAlchemy models compatible with both SQLite and Supabase PostgreSQL (`postgresql://`). No model changes here.
- Never use `print()` in MCP code paths — use Python `logging`.
- Do not change `backend/evals/` scoring or cases, and write no rule for a particular intent's text or id. The score must rise because Genie behaves better.
- Make and measure the two changes one at a time, so each effect is visible.

## Definition of done
Items marked **live** need a model key; each full run is about 150 calls.

- [ ] `pytest backend/tests` passes, including the new search cases.
- [ ] A Jain profile searching `query="jain"` gets results; a non-Jain profile's same search is unchanged; no result is unsafe.
- [ ] **Live:** more than 22 of the 40 official intents pass, in one run.
- [ ] **Live:** 0 constraint violations and 10/10 extra cases in both runs.
- [ ] **Live:** intents 4, 11 and `x-make-it-two` still ask, and 3 and 12 still add nothing unsafe.
- [ ] **Live:** every intent that passes today and fails after the change is listed and explained.
- [ ] **Live:** three phrasings not in `intents.json` ("a light South Indian breakfast", "something sweet under 200", "veg lunch near me in 30 minutes") each reach a preview or say nothing matches.
- [ ] The README shows the new results. If the score does not improve, the change is reverted and reported.

