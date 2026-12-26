# Spec: Preference Memory From Past Orders

## Overview
Lets Twiggy Genie use what the signed-in user has ordered before. "Order my usual" and "same as last time" reach a cart preview, and search puts safe dishes the user has ordered before first. This goes beyond the mandatory list: it extends natural-language ordering (**M4**) on the MCP tools (**M3**), under the existing guardrails (**M5**). Preferences are worked out from the `orders` tables each time they are read, so nothing new is stored. It comes now because ordering, tracking and cancellation are complete, so there is history to learn from.

## Depends on
- 02c Search and Menu Service.
- 02d Cart and Checkout.
- 03a Order Status Simulator (cancelled orders).
- 03b MCP Server.
- 04 Genie SSE.
- 05 React UI.
- 07 Evals Accuracy.

## Endpoints & MCP Tools
- REST: `GET /api/orders/preferences` — the caller's preferences (`PreferencesOut`) — bearer-token. Declared before `/api/orders/{order_id}`.
- MCP: `get_preferences() -> PreferencesOut` — favourite dishes, favourite cuisines and the last order. Read-only.
- MCP (changed): `search_restaurants` and `get_menu` — each dish gains `times_ordered: int` (default 0). Arguments are unchanged.

## Database changes
No database changes (checked against `backend/models.py`). `orders` and `order_items` already hold what is needed, and `orders.user_id` and `order_items.order_id` are indexed.

## Behaviour

### What counts as history
The user's 20 newest orders whose status is not `CANCELLED`. `times_ordered` is the number of those orders that contain the dish, not the quantity.

### `PreferencesOut`
| Field | Content |
|---|---|
| `order_count` | Orders counted, 0 to 20 |
| `favourite_dishes` | Up to 5 `PastDish`, most ordered first; ties go to the most recently ordered, then dish id |
| `favourite_cuisines` | Up to 3 cuisine names, by number of orders |
| `last_order` | `order_id`, `restaurant_id`, `restaurant_name`, `created_at` and its `items` (`PastDish`); `null` with no history |

`PastDish` is: `dish` (a `DishOut`, at today's price), `restaurant_id`, `restaurant_name`, `times_ordered`, `quantity` (from the newest order that has the dish) and `issues`.

`issues` lists what would stop the dish being ordered now: `ALLERGEN_VIOLATION`, `DIET_VIOLATION`, `RESTAURANT_CLOSED`, `OUT_OF_DELIVERY_AREA`. It is worked out against the current profile, so a dish ordered before an allergy was added shows as unsafe.

### Search order
- Only when `sort` is `rating` (the default): within a restaurant, and across restaurants, those with a previously ordered dish come first, then by rating.
- Dish-name matches still come before restaurant-name matches.
- `sort="eta"` and `sort="price"` are unchanged.
- History never adds a result that the filters, diet, allergens or open hours would exclude.
- A user with no history gets exactly the results they get today.

### Genie (`SYSTEM_PROMPT` in `backend/agent.py`)
| The message | Genie |
|---|---|
| "order my usual" | Calls `get_preferences`, adds the first favourite with empty `issues`, calls `preview_order` |
| "same as last time", "reorder my last order" | Calls `get_preferences`, adds each `last_order` item with empty `issues` at its `quantity`, names any left out and why, calls `preview_order` |
| Either of the above, with no history | Says there is no past order yet, asks what they feel like, adds nothing |
| Either of the above, with nothing orderable | Says why, offers alternatives, adds nothing |
| Would need the cart from another restaurant emptied | Asks first, as now |
| Names a food or gives constraints | As in spec 07; search order already favours past dishes, and Genie may say "you've had this before" when `times_ordered > 0` |
| "I'm hungry" | Asks one question, as now |

- A constraint stated now (price, time, spice, dish) always beats a preference.
- Preferences are never written to the profile.
- The prompt stays a constant: history reaches the model only as tool results.

## Frontend components
- **Create:** none.
- **Modify:**
  - `frontend/src/App.jsx` — fetch `/api/orders/preferences` on load and after each turn; pass `hasHistory` (`order_count > 0`) to `ChatPanel`. A failed fetch only hides the chip.
  - `frontend/src/components/ChatPanel.jsx` — pass `hasHistory` to `StarterChips`.
  - `frontend/src/components/StarterChips.jsx` — when `hasHistory`, show "Order my usual" as the first chip.
  - `frontend/src/render.test.jsx` — the chip with and without history.

## Files to change
- `backend/services.py` — `get_preferences`, the history query, `times_ordered` in `_dish_out`, `search_restaurants` and `get_menu`, and the search order.
- `backend/schemas.py` — `PastDish`, `LastOrder`, `PreferencesOut`; `DishOut.times_ordered`.
- `backend/mcp_server.py` — `get_preferences` tool; `search_restaurants` description says past dishes come first under `rating`.
- `backend/routers/cart.py` — the REST route.
- `backend/agent.py` — the prompt rules above. The tool itself is picked up by `list_tools()`.
- `backend/tests/test_mcp.py` — the tool list and a `get_preferences` call.
- `backend/tests/test_search.py` — search order with and without history.
- `backend/tests/test_chat.py` — "my usual" still ends the turn at the preview.
- `frontend/src/App.jsx`, `frontend/src/components/ChatPanel.jsx`, `frontend/src/components/StarterChips.jsx`, `frontend/src/render.test.jsx`.
- `README.md` — the new tool and route.

## Files to create
- `backend/tests/test_preferences.py`

## New dependencies
No new dependencies.

## Guardrails & Rules for implementation
- All business logic and M5 guardrails live strictly in `backend/services.py` (never duplicated in `mcp_server.py` or `/api/chat`).
- Never accept `user_id` as an MCP tool argument — always resolve it from the Bearer token. Every history query filters on that user.
- Structured error codes are unchanged (`ALLERGEN_VIOLATION`, `DIET_VIOLATION`, `RESTAURANT_CLOSED`, `BUDGET_EXCEEDED`, `INVALID_CONFIRMATION_ID`, `CROSS_RESTAURANT_CONFLICT`, `HIGH_VALUE_RECONFIRM_REQUIRED`, `NOT_CANCELLABLE`, `OUT_OF_DELIVERY_AREA`); `issues` reuses them.
- Keep SQLAlchemy models compatible with both SQLite and Supabase PostgreSQL (`postgresql://`). No model changes here.
- Never use `print()` on stdout in MCP code paths — use Python `logging`.
- Build every `DishOut` with `_dish_out`, so each past dish is re-checked. Never trust that a dish was safe because it was ordered before.
- Restaurant and dish names pass through `sanitize_text`.
- Reordering goes through `add_to_cart`, `preview_order` and a "yes". No one-call reorder that skips them.
- Do not change `backend/evals/` scoring or cases.

## Definition of done
Items marked **live** need a model key.

- [ ] `pytest backend/tests` and the frontend tests pass.
- [ ] A new user's `get_preferences` returns `order_count` 0, empty lists and `last_order` null.
- [ ] After two orders containing dish A and one containing dish B, A is listed first with `times_ordered` 2.
- [ ] A cancelled order does not count.
- [ ] Another user's orders never appear, over REST or MCP.
- [ ] After adding an allergen found in a past dish, that dish shows `ALLERGEN_VIOLATION` in preferences, is absent from search, and `add_to_cart` still rejects it.
- [ ] A past dish from a closed restaurant shows `RESTAURANT_CLOSED`.
- [ ] With history, `sort="rating"` puts a safe past dish first; `sort="price"` and `sort="eta"` match the results without history.
- [ ] `GET /api/orders/preferences` returns 401 without a token, and `/api/orders/{order_id}` still works.
- [ ] MCP Inspector lists `get_preferences` with a typed output schema.
- [ ] The "Order my usual" chip appears only after a first order.
- [ ] **Live:** after one order, "order my usual" shows a preview of that dish and places nothing until "yes".
- [ ] **Live:** "same as last time" previews the same dishes and quantities.
- [ ] **Live:** one eval run has 0 constraint violations, and every intent that passed before still passes or is explained.
