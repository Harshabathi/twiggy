# Plan: 02d Cart and Checkout

Spec: `.claude/specs/02d-cart-checkout.md`

**On approval:** save this plan to `.claude/plans/02d-cart-checkout.md` and stop. Build it separately with `/build-feature 02d-cart-checkout`.

## Context
`get_menu` deliberately returns unsafe dishes and closed restaurants, so nothing stops them being ordered until the write path checks them. This step adds cart, preview and place-order (M2, M5, and the confirmation flow M3 and M4 need), and labels why each search result matched.

## Decisions from review
- **Flag name:** `high_value_confirmed` replaces the spec's `confirm_high_value`.
- **`cart_hash`:** `restaurant_id` plus sorted `(dish_id, quantity)` pairs, nothing else and no mutation counter. A cart changed and changed back keeps its confirmation id until it expires (5 minutes) or is used.
- **Price and address changes still cancel a confirmation**, checked outside `cart_hash`: the stored `total` and a new `confirmations.delivery_hash` column (address, city, lat, lng).
- **Genie rule (M4):** the `/api/chat` loop must end its turn after `preview_order` or `HIGH_VALUE_RECONFIRM_REQUIRED`, and call `place_order` (with `high_value_confirmed=True` above ₹2,000) only after a new user message. Not built in this step; recorded in the spec and `CLAUDE.md`.

## Files
| File | Change |
|---|---|
| `backend/models.py` | `Cart`, `CartItem`, `Confirmation`, `Order`, `OrderItem` |
| `backend/schemas.py` | Request and response models, `DishOut.matched_by` |
| `backend/services.py` | Delivery-area check, cart, preview, place, search ordering |
| `backend/routers/cart.py` | New: `cart_router` (`/api/cart`), `orders_router` (`/api/orders`) |
| `backend/main.py` | Include both routers, extend `_STATUS` |
| `CLAUDE.md` | Add `OUT_OF_DELIVERY_AREA` to the error codes, and the Genie rule |
| `.claude/specs/02d-cart-checkout.md` | Apply the decisions from review, first |
| `backend/tests/test_cart.py` | New |

No new dependencies or settings (`confirmation_ttl_seconds`, `high_value_threshold` exist).

## Reuse
- `services.py`: `check_restaurant_open`, `check_dish`, `dish_violations`, `check_budget`, `check_high_value`, `sanitize_text`, `calculate_eta`, `_eta_origin`, `_normalize_city`, `_now`, `_invalid`, `ServiceError`
- `deps.get_current_user`, `database.get_db`; thin-handler pattern of `routers/restaurants.py`
- Test fixtures `sessions`, `client`, `auth`, `RESTAURANTS`, `DISHES`: import from `tests/test_search.py`

## Build order

### 0. Spec
Rename the flag, rewrite the `cart_hash` paragraph, add `delivery_hash` to the `confirmations` row, and state the Genie rule as a MUST under "Limit of the reconfirmation rule".

### 1. `models.py`
Columns as in the spec's "Database changes" table. `Cart.items` and `Order.items` use `cascade="all, delete-orphan"`; `CartItem.dish` relationship. Generic types only. `Confirmation` has both `cart_hash` and `delivery_hash`. `create_all` adds the tables to an existing `twiggy.db` at startup.

### 2. `schemas.py`
- In: `CartItemIn(dish_id, quantity=1, replace_cart=False)`, `QuantityIn(quantity)`, `PreviewIn(max_total=None)`, `OrderIn(confirmation_id, high_value_confirmed=False)`. No range constraints; `services.py` checks them.
- Out: `CartItemOut`, `CartOut`, `PreviewOut(CartOut)`, `OrderItemOut`, `OrderOut`.
- `DishOut.matched_by: Literal["dish_name", "restaurant_name"] | None = None`.

### 3. `services.py`: errors and checks
- `ErrorCode.OUT_OF_DELIVERY_AREA`, `CatalogErrorCode.DISH_NOT_FOUND`.
- `check_delivery_area(user, restaurant)`: compare `restaurant.city.lower()` with `_normalize_city(user.city).lower()`.
- `_check_orderable(user, restaurant, dish)`: open, then area, then dish. **The one function every write path calls.** Argument order is `check_dish(user, dish)`.

### 4. `services.py`: cart
- `_find_cart(db, user)` filters on `user.id`; `view_cart` never creates a row.
- `_cart_out(user, cart)`: the only builder of `CartOut`. `violations` come from `dish_violations`; `issues` also reports closed restaurant and wrong city, catching the errors from the two restaurant checks.
- `add_to_cart`: validate quantity 1–50 → load dish (`DISH_NOT_FOUND`) → `_check_orderable` → restaurant conflict → resulting quantity ≤ 50 → mutate → commit. Every check runs before any change, so a rejected `replace_cart` keeps the old cart.
- `set_cart_quantity`: 0–50. `0` removes without checks (no-op if absent). Above 0 on a dish not in the cart raises `VALIDATION_ERROR` (the spec is silent here).
- `clear_cart`; an empty cart has `restaurant_id = None`.
- MCP clients can call `add_to_cart` in parallel, so on `IntegrityError` (unique cart or item) roll back and retry once.

### 5. `services.py`: preview and place
- `_check_cart(user, cart)`: `_check_orderable` for every item, and every dish belongs to `cart.restaurant_id` (`CROSS_RESTAURANT_CONFLICT`, in case parallel adds mixed two).
- `_cart_hash(cart)`: SHA-256 of JSON over `restaurant_id` and sorted `(dish_id, quantity)` pairs.
- `_delivery_hash(user)`: SHA-256 of JSON over address, city, lat, lng.

`preview_order`:
1. `max_total`, if given, must be above 0. Empty cart → `VALIDATION_ERROR`.
2. `_check_cart`, then `check_budget(total, max_total)`.
3. Delete this user's unused confirmations, insert a new one (`secrets.token_urlsafe(32)`), commit.
4. `eta_min` is the largest `calculate_eta` among the items.

`place_order`, in this order:
1. Load the confirmation by id **and** `user_id`; it must be unused and unexpired.
2. Cart must be non-empty.
3. `_check_cart` (before the hash, so a new allergy or closure gives its specific code).
4. `cart_hash`, `delivery_hash` and `total` must all match the confirmation.
5. Above the threshold: if `high_value_asked_at` is null, set it, **commit**, raise `HIGH_VALUE_RECONFIRM_REQUIRED`. Otherwise `check_high_value(total, high_value_confirmed)`.
6. Claim with `update(Confirmation).where(id, used_at.is_(None))`; `rowcount != 1` is invalid.
7. Create the order (`PLACED`, sanitized names), empty the cart, single commit.

Steps 1, 2, 4 and 6 raise the same `INVALID_CONFIRMATION_ID` message. `autoflush=False`, so flush wherever a later query depends on a change.

### 6. Search `matched_by`
In `search_restaurants`, when there is a query set `"dish_name"` if it is in the sanitized dish name, else `"restaurant_name"`.
- Dish key: `(matched_by == "restaurant_name", *sort key)`.
- Restaurant key: `(all matches are restaurant_name, *sort key)`.

Without a query both flags are false, so current ordering is unchanged. `eta_min`, `price` sort values and `hidden_unsafe_matches` stay as they are.

### 7. Routes, `main.py`, `CLAUDE.md`
- `GET /api/cart`, `POST /api/cart/items`, `PUT /api/cart/items/{dish_id}`, `DELETE /api/cart`, `POST /api/cart/preview` (body optional), `POST /api/orders`; all depend on `get_current_user`.
- `_STATUS`: 404 `DISH_NOT_FOUND`; 409 `RESTAURANT_CLOSED`, `CROSS_RESTAURANT_CONFLICT`, `HIGH_VALUE_RECONFIRM_REQUIRED`; 422 `ALLERGEN_VIOLATION`, `DIET_VIOLATION`, `OUT_OF_DELIVERY_AREA`; the rest default to 400.
- Update the TODO comments in `models.py`, `services.py`, `main.py`.

### 8. `tests/test_cart.py`
One test per "Definition of done" item. Pick dishes from the dataset (`D0001` ₹343, `D0002` nonveg, `D0003` tree_nut, closed `R013`). Tests that close a restaurant restore it in `finally`, because the database is module-scoped. Expiry is tested by moving `expires_at` into the past. Changing a quantity and restoring it keeps the id valid; a price or address change does not. Also: unknown dish → 404, rejected calls create no order, menu dishes have `matched_by: null`.

## Verification
From the project root:
1. `.venv\Scripts\python.exe -c "from backend.main import app"`
2. `.venv\Scripts\python.exe -m pytest backend/tests -v`
3. Live check on a throwaway database, leaving `twiggy.db` alone: set `DATABASE_URL` to a SQLite file in the scratchpad, run `python -m backend.seed`, start uvicorn on a spare port, then eval token → add → preview → place (and the ₹2,000 two-call flow), and stop the server.

## Known limits
- The server forces a second call above ₹2,000 but cannot prove a human answered. Genie enforces that through the rule above; other MCP clients rely on their own tool-approval prompts.

## Out of scope
MCP tools, `track_order`, `cancel_order`, status simulator, frontend.
