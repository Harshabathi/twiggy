# Plan: Group orders from one shared link (spec 09)

## Context
Twiggy Genie only supports one person's cart. Spec `.claude/specs/09-group-orders.md` (the request said `09-group-order.md`) lets a host share a link, friends sign in and add their own dishes, and the host places one order to their address. The key safety rule: each dish is checked against the diet and allergens of **the person who added it**, in `backend/services.py`.

Work on a new `group-order` branch off `main`. No commits unless asked. Leave `.claude/settings.json` alone. No new dependencies; `create_all` adds the new tables.

## Steps
Backend first (0-6), with `pytest backend/tests` green before the frontend.

### 0. Save the plan
Copy this file to `.claude/plans/09-group-orders.md` for `/build-feature 09-group-orders`.  

### 1. Models, config, schemas
- `backend/models.py`: `GroupOrder`, `GroupMember`, `GroupItem` exactly as in the spec's "Database changes". `GroupOrder.items` and `.members` ordered by id, `cascade="all, delete-orphan"`; `GroupItem.dish` relationship.
- `backend/config.py`: `group_ttl_seconds: int = 7200`.
- `backend/schemas.py`: `GroupCreateIn(restaurant_id)`, `GroupJoinIn(code)`, `GroupItemOut`, `GroupOrderOut`, `GroupPreviewOut(GroupOrderOut)` with `confirmation_expires_at: UtcDatetime`. Reuse `QuantityIn`, `PreviewIn`, `OrderIn`, `OrderOut`.

### 2. `backend/services.py`: share placement code
Refactor `place_order` with no behaviour change, then run `test_cart.py` and `test_mcp.py`:
- `_issue_confirmation(db, user, content_hash, total, now)`: the delete-unused-then-add block in `preview_order`.
- `_load_confirmation(db, user, id, now)`: the lookup, used and expiry checks.
- `_claim_confirmation(db, user, confirmation, content_hash, total, high_value_confirmed, now)`: hash comparison, high-value double ask, conditional `used_at` update.
- `_new_order(db, user, restaurant_id, total, lines, confirmation_id, now)`: builds the `Order` and its `OrderItem`s (names sanitized).

### 3. `backend/services.py`: group logic
Add `GroupErrorCode` (`GROUP_NOT_FOUND`, `NOT_GROUP_HOST`, `GROUP_NOT_OPEN`, `GROUP_FULL`) to the `ServiceError` type.

Helpers:
- `_group_for(db, user, group_id, host=False)`: non-member or bad id gives `GROUP_NOT_FOUND`; non-host gives `NOT_GROUP_HOST`.
- `_group_status(group, now)`: `OPEN`/`LOCKED` past `expires_at` reads as `EXPIRED`.
- `_hold_group(db, group, from_statuses, to_status)`: conditional `UPDATE` (also checking expiry); zero rows gives `GROUP_NOT_OPEN`. Run it **before** reading or writing items or members, so a friend's edit cannot slip in while the host locks, and the 10-member limit cannot be raced.
- `_member_name(group, user)`: `sanitize_text(user.name)`, falling back to `Friend N` by join order.
- `_group_out(db, user, group)`: the only builder of `GroupOrderOut`. Reuses `_restaurant_issues(host, restaurant)` and `dish_violations(owner, dish)`. `code` for the host only; no other profile fields. `order_status` uses `_current_status`.
- `_group_hash(group)`: `_hash_json(["group", id, restaurant_id, sorted([user_id, dish_id, qty])])`.
- `_check_group(host, group, owners)`: for each item, `check_restaurant_open`, `check_delivery_area(host, ...)`, `check_dish(owner, dish)`, same-restaurant check.

Public functions:

| Function | Rules |
|---|---|
| `create_group_order` | Restaurant exists, is open, delivers to host; `code = secrets.token_urlsafe(16)`, never logged; host is first member |
| `join_group_order` | An existing member gets the view in any status. A new member needs `OPEN` and fewer than 10 members |
| `view_group_order` | Member only |
| `set_group_item` | `_check_quantity(q, lowest=0)`; hold `OPEN`; `q > 0` checks open, host's delivery area, group's restaurant, caller's diet and allergens. `q = 0` is never blocked by safety checks |
| `remove_group_item` | Host, `OPEN` |
| `preview_group_order` | Host; hold `OPEN` or `LOCKED` to `LOCKED`; non-empty; `_check_group`; `check_budget(total, max_total)`; issue confirmation; ETA is the slowest dish to the host. Any failure rolls back, so an open group stays open |
| `unlock_group_order` | Host, `LOCKED` to `OPEN`; delete the host's unused confirmation **whose hash is this group's**, so a newer solo preview survives |
| `place_group_order` | Host; `_load_confirmation` first (so a voided id reports `INVALID_CONFIRMATION_ID`); require `LOCKED`; `_check_group`; `_claim_confirmation`; move `LOCKED` to `PLACED`; `_new_order` with quantities summed per dish; set `order_id`; one commit. The solo cart is untouched |
| `cancel_group_order` | Host, `OPEN` or `LOCKED` to `CANCELLED` |

### 4. `backend/services.py`: preference memory
A group order must count only the host's own dishes.
- `_past_orders` returns small read-only records (`id`, `restaurant_id`, `restaurant`, `created_at`, `items[dish_id, order_id, quantity]`). For group orders, items come from the host's `GroupItem`s. Never assign to `order.items` (delete-orphan would delete rows).
- Exclude group orders where the host added nothing **in the SQL**, so the 20-order limit still holds.
- `_times_ordered` and `get_preferences` keep their logic on the new records.

### 5. Routes and errors
- New `backend/routers/group_orders.py`: thin wrappers for the nine routes in the spec, following `routers/cart.py`.
- `backend/main.py`: include the router; add the four codes to `_STATUS` (404, 403, 409, 409).

### 6. MCP and Genie
- `backend/mcp_server.py`: `create_group_order`, `join_group_order`, `view_group_order`, `set_group_item`, `preview_group_order`, `unlock_group_order`, `place_group_order`, using the `caller()` pattern and existing annotations. Add to `_INSTRUCTIONS`: show the group preview and wait for the host's yes before placing.
- `backend/agent.py`: `_list_tools` hides a `_HIDDEN_TOOLS` set (`place_order` plus the seven). `offered` then refuses them too.

### 7. Backend tests
- New `backend/tests/test_group_orders.py`, reusing `sessions`, `client`, `auth` (`test_search`) and `CLOSED_DISH`, `order_count` (`test_cart`): one test per backend item in the spec's Definition of done. Restore any restaurant toggled closed, since the database is shared by the module.
- `test_mcp.py`: extend `TOOLS`; one group flow over MCP.
- `test_chat.py`: the model is offered no group tool.
- `test_preferences.py`: after a group order, the host's history has only the host's dishes; none if the host added nothing.

### 8. Frontend
- New `frontend/src/group.js` (+ `group.test.js`): capture `#group=<code>` into `sessionStorage` and clear the hash; read and clear the code; keep the active group id.
- `App.jsx`: capture on load and on `hashchange` (a link pasted into an open tab does not reload); after `user` loads, call `join`, then clear the code whether it worked or failed, showing any error. Show `GroupOrderPage` in place of chat and cart, with "Back to Genie" and "Return to group order". Sign out clears the group id but keeps a pending code, because an expired token also signs out.
- New `components/GroupOrderPage.jsx`: a container (5 s polling while `OPEN`/`LOCKED`, newest-request-wins ref as in `OrderStepper.jsx`) and a presentational `GroupOrderView` for tests. Menu from `/api/restaurants/{id}/menu` with unsafe dishes disabled; items by member; totals; host controls: copy link, remove item, review, edit again, confirm (second confirm on `HIGH_VALUE_RECONFIRM_REQUIRED`), cancel. Reuse `GuardrailAlert`, `guardrail()`, `ui.js`, `useNow`.
- `AuthScreen.jsx`: with a pending code, open in signup mode, show the join message, hide the demo button.
- `CartPanel.jsx`: "Start a group order" when the cart has a restaurant.
- `guardrails.js`: labels for the four group codes (not listed in the spec).
- `render.test.jsx`: host view, member view (no code, no host controls), names rendered as plain text.

### 9. Docs
`README.md` (routes, tools, how to try it) and `ARCHITECTURE.md`.

## Verification
1. `pytest backend/tests` and `npm test` / `npm run build` in `frontend/`.
2. Run `uvicorn backend.main:app` and `npm run dev`. Host in a normal window: add a dish, start a group, copy the link. Friend in a private window: open it, sign up with an allergen, see that dish disabled, add a safe one. Host sees it within 5 s, reviews, confirms, and the order stepper appears. Drive this with Playwright.
3. MCP: list tools over `/mcp` with two eval tokens and run create, join, set item, preview, place.
4. Ask Genie for a normal order to confirm chat is unchanged.

Not covered: a live eval run (needs a model key) and a test against Postgres.