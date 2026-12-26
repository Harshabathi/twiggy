# Plan: Preference memory from past orders (spec 08)

## Context
Genie treats every user as new, although `orders` / `order_items` already record what they bought. Spec `.claude/specs/08-preference-memory.md` adds: "order my usual" / "same as last time" reaching a cart preview, previously ordered safe dishes ranking first in search, a `get_preferences` MCP tool and REST route, and an "Order my usual" chip. No database or dependency changes. Guardrails stay as they are: history never widens what a user can see or order.

Work on the current `memory` branch. No commits unless asked.

## Steps

### 0. Save the plan in the repo
Copy this plan to `.claude/plans/08-preference-memory.md`, so `/build-feature 08-preference-memory` can find it.

### 1. `backend/schemas.py`
- `DishOut.times_ordered: int = 0`
- `PastDish`: `dish: DishOut`, `restaurant_id`, `restaurant_name`, `times_ordered`, `quantity`, `issues: list[str]`
- `LastOrder`: `order_id`, `restaurant_id`, `restaurant_name`, `created_at: UtcDatetime`, `items: list[PastDish]`
- `PreferencesOut`: `order_count`, `favourite_dishes: list[PastDish]`, `favourite_cuisines: list[str]`, `last_order: LastOrder | None`

### 2. `backend/services.py`
- **History query** `_past_orders(db, user)`: the user's 20 newest orders with `status != ORDER_CANCELLED`, ordered by `Order.id` desc, `selectinload` of items and restaurant.
- **Counts** `_times_ordered(orders) -> Counter`: number of orders containing each dish id (a set per order, not quantity).
- **`_dish_out`**: add `times_ordered: int = 0`. It stays the only `DishOut` builder.
- **`search_restaurants`**: compute counts once. When `filters.sort == "rating"`, add "not previously ordered" to both sort keys, after the dish-name-match key:
  - dishes: `(restaurant_name_only, not d.times_ordered, _DISH_ORDER[sort](d))`
  - restaurants: `(all restaurant_name_only, not any ordered, _RESTAURANT_ORDER[sort](...))`
  - `eta` and `price` keys keep their current behaviour. Filtering code is untouched.
- **`get_menu`**: pass counts to `_dish_out`; order unchanged.
- **`_restaurant_issues(user, restaurant)`**: extract the open/delivery-area loop now inside `_cart_out`, and use it in both places.
- **`get_preferences(db, user) -> PreferencesOut`**:
  - Load the dishes in one `select(Dish).where(Dish.id.in_(...))`; skip any that no longer exist.
  - `issues` = `_restaurant_issues` + `dish_violations` (current profile).
  - `dish` from `_dish_out` with `_eta_origin`; names through `sanitize_text`.
  - Favourites: top 5 by (count desc, most recent order, dish id). `quantity` from the newest order with that dish.
  - Cuisines: top 3 by order count, ties to the most recent.

### 3. `backend/routers/cart.py`
`@orders_router.get("/preferences", response_model=schemas.PreferencesOut)`, declared **before** `/{order_id}`, calling the service.

### 4. `backend/mcp_server.py`
- `get_preferences()` tool with `_READ`, same `caller()` pattern as the others, no arguments.
- `search_restaurants` docstring: under `sort="rating"`, dishes the user ordered before come first.
- `_INSTRUCTIONS`: one line telling external clients to call `get_preferences` for "my usual" or a reorder.

### 5. `backend/agent.py`
- `SYSTEM_PROMPT`, new "Past orders" section (constant, no user data), following the spec table:
  - Call `get_preferences` only when the user refers to past orders.
  - "my usual": add the first favourite with empty `issues`, then `preview_order`.
  - "same as last time": add each `last_order` item with empty `issues` at its `quantity`, name any left out and why, then `preview_ordstory or nothing orderable: say so, offer alternatives, add nothing.
  - A constraint stated now beats a preference; `times_ordered > 0` may be mentioned as "you've had this before".
  - On a cart conflict, stop and ask. After a yes, add that dish with `replace_cart`, then the rest.
- In `_Turn.converse`, set `pending_cart_conflict` only if it is still `None`. A multi-dish reorder can raise several conflicts in one reply; today the last one wins, so the retry of the first dish would be refused.

`get_preferences` reaches the model automatically through `_list_tools`.

### 6. Backend tests
- **New `backend/tests/test_preferences.py`**, reusing `sessions`, `auth` (`test_search.py`), `CLOSED_DISH`, `OTHER_DISH` (`test_cart.py`); a helper places orders through `add_to_cart` → `preview_order` → `place_order`:
  - empty history; A twice and B once ranks A first with `times_ordered == 2`
  - cancelled order ignored; another user's orders never appear
  - allergen added later: `ALLERGEN_VIOLATION` in `issues`, dish absent from search, `add_to_cart` rejects it
  - restaurant closed after the order (set `is_open=False`, restore afterwards, since `sessions` is module-scoped): `RESTAURANT_CLOSED`
  - REST 401 without a token; `/api/orders/{id}` still works
- `test_search.py`: with history, `rating` puts the past dish and its restaurant first; `price` and `eta` equal the no-history results once `times_ordered` is ignored.
- `test_mcp.py`: add `get_preferences` to `TOOLS`; call it after the order in `test_order_from_search_to_cancel`, before cancelling.
- `test_chat.py`: "order my usual" with a scripted model (`get_preferences`, `add_to_cart`, `preview_order`) ends at the preview and places nothing; two conflicts in one reply keep the first dish id.

### 7. Frontend
- `App.jsx`: `hasHistory` state; `loadPreferences` (`api("/api/orders/preferences")`) on mount and in `send`'s `finally`, next to `loadCart`; errors ignored. Pass to `ChatPanel`.
- `ChatPanel.jsx`: forward `hasHistory` to `StarterChips`.
- `StarterChips.jsx`: prepend "Order my usual" when `hasHistory`.
- `render.test.jsx`: chip present with history, absent without.

### 8. Docs
`README.md` "Tools" section: add `get_preferences`, the REST route and one sentence on ranking. `ARCHITECTURE.md` needs no change (its `/api/orders` label already covers the route).

## Verification
1. `pytest backend/tests` and `npm test` / `npm run build` in `frontend/`.
2. Run `uvicorn backend.main:app` and `npm run dev`. With the demo account: no chip at first; place an order; the chip appears; cancel the order and it disappears after the next turn.
3. MCP Inspector on `/mcp` with a Bearer token: `get_preferences` is listed with an output schema and returns the order; search shows `times_ordered`.
4. **Live (needs a model key):** "order my usual" and "same as last time" preview the right dishes and quantities and place nothing until "yes".
5. **Live:** one run of `backend/evals/run_evals.py` (about 150 model calls): 0 constraint violations, and any intent that newly fails is explaineder`.
  - No hi. Eval users have no history, so search order is the same for them; only the promp t and tool list change.

If no key is available, items 4 and 5 are reported as not run.

