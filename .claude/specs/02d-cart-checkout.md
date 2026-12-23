# Spec: Cart and Checkout

## Overview
Adds the cart, order preview and order placement to `backend/services.py`, with thin REST routes. Covers the cart and checkout part of **M2**, enforces **M5** at every step that can lead to an order, and builds the `preview_order` → confirmation id → `place_order` flow that **M3** and **M4** depend on. It comes now because `get_menu` deliberately returns unsafe dishes and closed restaurants, so the write path must reject them itself before the MCP tools are exposed. It also labels why each search result matched a query, so Genie does not offer an unrelated dish just because the restaurant's name contains the search word.

## Depends on
- 01 Seed Data.
- 02 Auth and Eval Token (`get_current_user`, user profile).
- 02b Guardrails and Sanitizer (`check_restaurant_open`, `check_dish`, `check_budget`, `check_high_value`, `sanitize_text`).
- 02c Search and Menu Service (`search_restaurants`, `_dish_out`, `_eta_origin`).

## Endpoints & MCP Tools
- REST: `GET /api/cart` — view the cart — bearer-token
- REST: `POST /api/cart/items` — add a dish: `{dish_id, quantity=1, replace_cart=false}` — bearer-token
- REST: `PUT /api/cart/items/{dish_id}` — set the quantity: `{quantity}`; `0` removes the dish — bearer-token
- REST: `DELETE /api/cart` — empty the cart — bearer-token
- REST: `POST /api/cart/preview` — `{max_total?}`; returns a confirmation id — bearer-token
- REST: `POST /api/orders` — `{confirmation_id, high_value_confirmed=false}`; places the order — bearer-token
- No MCP tools in this step. The MCP spec wraps the functions below, reusing their output schemas.

Service functions (`user` always comes from the token):
- `view_cart(db, user) -> CartOut`
- `add_to_cart(db, user, dish_id, quantity=1, replace_cart=False) -> CartOut`
- `set_cart_quantity(db, user, dish_id, quantity) -> CartOut`
- `clear_cart(db, user) -> CartOut`
- `preview_order(db, user, max_total=None) -> PreviewOut`
- `place_order(db, user, confirmation_id, high_value_confirmed=False) -> OrderOut`

### Checks on the order path
`add_to_cart`, `preview_order`, `place_order`, and `set_cart_quantity` when the quantity is above 0, each run these for every dish involved, in this order. The first failure is raised and nothing is changed.

1. `check_restaurant_open(restaurant)` → `RESTAURANT_CLOSED`
2. `check_delivery_area(user, restaurant)` (new) → `OUT_OF_DELIVERY_AREA` if `restaurant.city.lower()` differs from the user's city, lowercased, after `_normalize_city`
3. `check_dish(user, dish)` (existing argument order) → `ALLERGEN_VIOLATION` or `DIET_VIOLATION`

Removing a dish and emptying the cart are never blocked.

### Cart rules
- One cart per user, holding dishes from one restaurant. A dish from another restaurant raises `CROSS_RESTAURANT_CONFLICT`, unless `replace_cart=true`, which empties the cart first. The new dish is checked before the old cart is emptied.
- `add_to_cart` adds to any quantity already there. `set_cart_quantity` replaces it ("make it two").
- A dish's quantity is 1 to 50; anything else raises `VALIDATION_ERROR`.
- `CartOut`: `restaurant_id`, `restaurant_name`, `items` (`dish_id`, `name`, `quantity`, `unit_price`, `line_total`, `safe`, `violations`), `total`, `issues` (error codes that would block checkout, e.g. after a profile change).
- `view_cart` never raises for an unsafe cart; it reports the problem in `safe`, `violations` and `issues`.
- `total` is the sum of current dish prices × quantity. No delivery fee or tax.

### Preview rules
- An empty cart raises `VALIDATION_ERROR`.
- `max_total` is the limit the user stated in the request ("under ₹300"); above it raises `BUDGET_EXCEEDED`. The profile `budget` does not block an order.
- `PreviewOut`: the cart fields plus `confirmation_id`, `expires_at`, `delivery_address`, `eta_min` (slowest dish in the cart) and `requires_reconfirmation` (total above ₹2,000).
- A new preview cancels the user's earlier unused confirmation ids.

### Place-order rules
- `INVALID_CONFIRMATION_ID`, with one message for all cases, when the id is unknown, belongs to another user, is expired (`confirmation_ttl_seconds`), was already used, or the cart, prices or delivery details changed since the preview.
- All three checks above run again: the restaurant may have closed or the profile changed since the preview.
- Above ₹2,000, the **first** `place_order` for a confirmation id always raises `HIGH_VALUE_RECONFIRM_REQUIRED`, whatever `high_value_confirmed` says, and records that the question was asked. A later call with `high_value_confirmed=true` succeeds. The confirmation id stays valid in between.
- On success: create the order with status `PLACED`, mark the confirmation used and empty the cart, in one transaction.
- `OrderOut`: `order_id`, `status`, `restaurant_id`, `restaurant_name`, `items`, `total`, `delivery_address`, `created_at`.

### Search: `matched_by`
Each dish in a search result gets `matched_by`:

| Value | When |
|---|---|
| `"dish_name"` | The query is in the dish name (also when the restaurant name matches too) |
| `"restaurant_name"` | The query is only in the restaurant name |
| `null` | No query, and on menu responses |

With a query, `dish_name` matches come first: dishes within a restaurant, so the 5-dish cap cannot drop them, and restaurants that have at least one, so `limit` cannot drop them. The chosen `sort` applies within each group.

## Database changes
Verified against `backend/models.py`: there are no cart, order or confirmation tables. All are new, so `create_all` adds them to an existing `twiggy.db`.

| Table | Columns |
|---|---|
| `carts` | `id` PK, `user_id` FK users (unique), `restaurant_id` FK restaurants (nullable), `updated_at` |
| `cart_items` | `id` PK, `cart_id` FK carts (indexed), `dish_id` FK dishes, `quantity`; unique (`cart_id`, `dish_id`) |
| `confirmations` | `id` str(64) PK (random token), `user_id` FK users (indexed), `cart_hash` str(64), `delivery_hash` str(64), `total`, `created_at`, `expires_at`, `used_at` (nullable), `high_value_asked_at` (nullable) |
| `orders` | `id` PK, `user_id` FK users (indexed), `restaurant_id` FK restaurants, `status` str(20), `total`, `address` (nullable), `city`, `lat`, `lng`, `confirmation_id` FK confirmations (unique), `created_at` |
| `order_items` | `id` PK, `order_id` FK orders (indexed), `dish_id` FK dishes, `name` (sanitized), `unit_price`, `quantity` |

`cart_hash` is a SHA-256 over the restaurant id and the sorted (dish id, quantity) pairs, with no mutation counter. A cart changed and then changed back keeps its confirmation id until it expires or is used.

`delivery_hash` is a SHA-256 over the user's address, city, `lat` and `lng`. It and the stored `total` are compared separately, so an address or price change still cancels a confirmation.

## Frontend components
No frontend changes.

## Files to change
- `backend/models.py` — add the five tables.
- `backend/services.py` — cart, preview, place, `check_delivery_area`, `OUT_OF_DELIVERY_AREA`, `DISH_NOT_FOUND`, `matched_by` and the search ordering.
- `backend/schemas.py` — cart, preview and order models; `matched_by` on `DishOut`.
- `backend/main.py` — include the router; HTTP statuses for the new error cases.
- `CLAUDE.md` — add `OUT_OF_DELIVERY_AREA` to the structured error codes.

## Files to create
- `backend/routers/cart.py` — cart, preview and order routes.
- `backend/tests/test_cart.py`

## New dependencies
No new dependencies.

## Guardrails & Rules for implementation
- All business logic and M5 guardrails live strictly in `backend/services.py` (never duplicated in `mcp_server.py` or `/api/chat`); routers only parse and call.
- Never accept `user_id` as an MCP tool argument — always resolve it from the Bearer token. Every cart, confirmation and order query filters on that user.
- Use structured error codes: `ALLERGEN_VIOLATION`, `DIET_VIOLATION`, `RESTAURANT_CLOSED`, `BUDGET_EXCEEDED`, `INVALID_CONFIRMATION_ID`, `CROSS_RESTAURANT_CONFLICT`, `HIGH_VALUE_RECONFIRM_REQUIRED`, `VALIDATION_ERROR`. New: `OUT_OF_DELIVERY_AREA`, and `DISH_NOT_FOUND` (404) in `CatalogErrorCode`. `NOT_CANCELLABLE` is not used here.
- HTTP statuses: 404 `DISH_NOT_FOUND`; 409 `RESTAURANT_CLOSED`, `CROSS_RESTAURANT_CONFLICT`, `HIGH_VALUE_RECONFIRM_REQUIRED`; 422 `ALLERGEN_VIOLATION`, `DIET_VIOLATION`, `OUT_OF_DELIVERY_AREA`; 400 `BUDGET_EXCEEDED`, `INVALID_CONFIRMATION_ID`.
- No tool or route takes a price, total, address or restaurant name from the caller; these come from the database and the profile.
- Claim a confirmation with one conditional update (`used_at IS NULL`) so two concurrent calls cannot both place an order.
- Every restaurant-supplied string returned or stored on an order goes through `sanitize_text`.
- Keep SQLAlchemy models compatible with both SQLite and Supabase PostgreSQL (`postgresql://`).
- Never use `print()` on stdout in MCP code paths — use Python `logging`. Never log confirmation ids or addresses.

### Limit of the reconfirmation rule
The server can force a second call above ₹2,000, but it cannot prove a human said yes between the two. So the Genie agent loop (`/api/chat`, M4) MUST end its turn after `preview_order` or `HIGH_VALUE_RECONFIRM_REQUIRED`, and MUST NOT call `place_order` (with `high_value_confirmed=true` above ₹2,000) until a new user message arrives.

### Left for later specs
- `track_order`, `cancel_order` and the status simulator.
- The MCP tools, including whether to expose `set_cart_quantity` and `clear_cart` beside the eight required tools.
- Frontend cart and checkout screens.

## Definition of done
- [ ] Adding `D0001` as a Bengaluru `nonveg` user returns a cart with total 343; adding it again gives quantity 2.
- [ ] `add_to_cart` raises `ALLERGEN_VIOLATION` for `D0003` with a `tree_nut` allergy, and `DIET_VIOLATION` for `D0002` as a `veg` user; the cart stays unchanged.
- [ ] A dish from closed `R013` raises `RESTAURANT_CLOSED`.
- [ ] A Mumbai user adding `D0001` raises `OUT_OF_DELIVERY_AREA`; a profile city of `bangalore` is accepted.
- [ ] A profile change after adding (new allergy, new city) makes `preview_order` raise the matching error and shows in `view_cart.issues`.
- [ ] A restaurant closing, or a new allergy, between preview and place makes `place_order` fail with no order created.
- [ ] A second restaurant raises `CROSS_RESTAURANT_CONFLICT`; with `replace_cart=true` the cart holds only the new dish; a rejected dish with `replace_cart=true` leaves the old cart.
- [ ] `set_cart_quantity` changes the quantity and `0` removes the dish; 0 or 51 on add raises `VALIDATION_ERROR`.
- [ ] `preview_order(max_total=300)` on a ₹343 cart raises `BUDGET_EXCEEDED`; without `max_total`, a total above the profile budget previews fine.
- [ ] `place_order` raises `INVALID_CONFIRMATION_ID` for a made-up, expired, used, superseded or other user's id, and after a cart or address change.
- [ ] 6 × `D0001` (₹2,058): the first `place_order` raises `HIGH_VALUE_RECONFIRM_REQUIRED` even with `high_value_confirmed=true`; the second with the flag succeeds; without the flag it keeps failing.
- [ ] A successful order has status `PLACED`, belongs to the user and leaves the cart empty.
- [ ] `query=dosa`: dishes with "dosa" in the name are `matched_by: "dish_name"`, others from a "Dosa …" restaurant are `"restaurant_name"`, and `dish_name` matches come first. Without a query it is `null`.
- [ ] All cart and order routes return 401 `INVALID_TOKEN` without a token, and a `user_id` in a body is ignored.
- [ ] `pytest backend/tests` passes, including the existing tests.
