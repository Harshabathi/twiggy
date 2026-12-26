# Spec: Group Orders From One Shared Link

## Overview
A host starts a group order at one restaurant and shares a link. Friends open it, sign in, and add their own dishes to one shared cart. The host previews the combined order, says yes, and pays for one delivery to the host's address. This goes beyond the mandatory list: it extends the commerce API (**M2**), MCP tools (**M3**) and guardrails (**M5**), with each dish checked against the diet and allergens of **the person who added it**. It keeps **M1**: every participant is a signed-in user, and the group order and resulting order belong to the host. It comes now because single-user carts, preview, placement and tracking are complete and can be reused.

## Depends on
- 02 Auth and Eval Token.
- 02b Guardrails and Sanitizer.
- 02c Search and Menu Service.
- 02d Cart and Checkout.
- 03a Order Status Simulator.
- 03b MCP Server.
- 04 Genie SSE.
- 05 React UI.
- 08 Preference Memory.

## Endpoints & MCP Tools
All need a bearer token. "Member" includes the host.

| REST | MCP tool -> output | Who | Description |
|---|---|---|---|
| `POST /api/group-orders` `{restaurant_id}` | `create_group_order(restaurant_id) -> GroupOrderOut` | any user | Start a group; the caller is host and first member |
| `POST /api/group-orders/join` `{code}` | `join_group_order(code) -> GroupOrderOut` | any user | Join by code; joining twice is harmless |
| `GET /api/group-orders/{group_id}` | `view_group_order(group_id) -> GroupOrderOut` | member | Items, totals, status |
| `PUT /api/group-orders/{group_id}/items/{dish_id}` `{quantity}` | `set_group_item(group_id, dish_id, quantity) -> GroupOrderOut` | member | Set the caller's quantity; 0 removes |
| `DELETE /api/group-orders/{group_id}/items/{item_id}` | none | host | Remove anyone's item |
| `POST /api/group-orders/{group_id}/preview` `{max_total?}` | `preview_group_order(group_id, max_total?) -> GroupPreviewOut` | host | Lock the group, check every item, return a `confirmation_id` |
| `POST /api/group-orders/{group_id}/unlock` | `unlock_group_order(group_id) -> GroupOrderOut` | host | Reopen for edits; voids the confirmation |
| `POST /api/group-orders/{group_id}/place` `{confirmation_id, high_value_confirmed}` | `place_group_order(group_id, confirmation_id, high_value_confirmed?) -> OrderOut` | host | Place the previewed order |
| `POST /api/group-orders/{group_id}/cancel` | none | host | Abandon a group that has not been placed |

Friends browse the menu with the existing menu route and `get_menu`, which already flags dishes against their own profile.

`GroupOrderOut`: `group_id`, `status` (`OPEN`, `LOCKED`, `PLACED`, `CANCELLED`, `EXPIRED`), `restaurant_id`, `restaurant_name`, `is_host`, `code` (host only, else null), `expires_at`, `items` (`item_id`, `dish_id`, `name`, `quantity`, `unit_price`, `line_total`, `member_name`, `mine`, `safe`, `violations`), `my_total`, `total`, `issues`, `order_status` (null until placed).

`GroupPreviewOut`: `GroupOrderOut` plus `confirmation_id`, `expires_at` of the confirmation as `confirmation_expires_at`, `delivery_address`, `eta_min`, `requires_reconfirmation`.

### Shared link
`<app origin>/#group=<code>`. The code is in the URL fragment, so it is not sent to the server or written to access logs on page load. The app keeps it in `sessionStorage` through login or signup, then calls `join`.

## Database changes
Three new tables (checked against `backend/models.py`). No existing table changes, so `create_all` is enough for an existing database.

- `group_orders`: `id` int PK; `host_id` FK `users.id`, indexed; `restaurant_id` FK `restaurants.id`; `code` String(32), unique; `status` String(12); `order_id` FK `orders.id`, nullable, unique; `created_at`, `expires_at` naive UTC.
- `group_members`: `id` int PK; `group_id` FK, indexed; `user_id` FK `users.id`; `joined_at`; unique (`group_id`, `user_id`).
- `group_items`: `id` int PK; `group_id` FK, indexed; `user_id` FK `users.id`; `dish_id` FK `dishes.id`; `quantity` int; unique (`group_id`, `user_id`, `dish_id`).

## Behaviour

### Lifecycle
- `OPEN` -> `LOCKED` (preview) -> `PLACED` (place). `unlock` returns `LOCKED` to `OPEN`. The host can cancel from `OPEN` or `LOCKED`.
- Items change only while `OPEN`, including removals.
- A group expires 2 hours after creation (`group_ttl_seconds` in `backend/config.py`). `EXPIRED` is worked out on read and accepts no joins, edits, preview or place.
- Limits: 10 members per group; quantity 1-50 per member per dish.

### Safety
- `set_group_item` with quantity above 0 runs: restaurant open, delivery area **of the host**, dish belongs to the group's restaurant, and allergen and diet **of the caller**.
- Preview and place run the same checks again for every item against its **owner's current profile**. One failing item blocks the order; the host removes it or unlocks.
- The host's own diet and allergens do not restrict friends' dishes, and the reverse.
- `max_total` and the above-₹2,000 double confirmation apply to the group total.
- The confirmation hash covers the word "group", the group id, restaurant, and every (user, dish, quantity). So a solo confirmation cannot place a group order, or the reverse, with no new column.
- Any new preview by the host, solo or group, voids the host's earlier confirmation, as today.

### After placing
- One `Order` is created for the host, with one `OrderItem` per dish (quantities summed across members). Tracking and cancellation are the existing host-only ones.
- Friends see `order_status` through `view_group_order`, and cannot track or cancel by order id.
- The host's solo cart is not touched.

### Preference memory (changes spec 08)
A group order must not teach the host their friends' tastes. For an order linked to a group, history counts only the host's own `group_items`, with the host's quantities. A group order in which the host added nothing is not history. Never edit `order.items` in memory to do this: the relationship deletes orphans.

### Privacy
- Other members see only a display name, dishes, quantities and prices. Never email, address, phone, budget, diet or allergen list.
- Display name is the user's `name` through `sanitize_text`, else `Friend N` by join order. A name is untrusted text that reaches other members' assistants.
- Another member's unsafe item shows the error code only.
- `delivery_address` appears only in the host's preview and order.

### Genie chat
Out of scope. `_list_tools` in `backend/agent.py` hides all group tools from the model, so chat behaviour and evals are unchanged. External MCP clients get them, with server instructions to show the preview and wait for the host's yes before `place_group_order`.

## Frontend components
- **Create:**
  - `frontend/src/components/GroupOrderPage.jsx`: menu with add controls, items grouped by member, totals, copy-link (host), "Review order", "Edit again", "Confirm order" and "Cancel group" (host). Refreshes every 5 seconds while `OPEN` or `LOCKED`.
  - `frontend/src/group.js`: read, keep and clear the code from the URL fragment.
  - `frontend/src/group.test.js`
- **Modify:**
  - `frontend/src/App.jsx`: show `GroupOrderPage` when a group is active; join after authentication; clear on sign out.
  - `frontend/src/components/AuthScreen.jsx`: with a pending code, say "Sign up or log in to join the group order" and open in signup mode, so a new friend enters diet and allergens first. Hide the demo account button, whose preset profile is not the friend's.
  - `frontend/src/components/CartPanel.jsx`: "Start a group order" for the cart's restaurant.
  - `frontend/src/render.test.jsx`: host and member views.

## Files to change
- `backend/models.py`: `GroupOrder`, `GroupMember`, `GroupItem`.
- `backend/services.py`: group logic and `GroupErrorCode`; history change; share the high-value and confirmation-claim steps with `place_order` rather than copying them.
- `backend/schemas.py`: `GroupOrderOut`, `GroupItemOut`, `GroupPreviewOut` and request bodies.
- `backend/config.py`: `group_ttl_seconds`.
- `backend/mcp_server.py`: the seven tools and instructions.
- `backend/agent.py`: hide the group tools.
- `backend/main.py`: include the router; status codes for `GroupErrorCode`.
- `backend/tests/test_mcp.py`, `backend/tests/test_chat.py`, `backend/tests/test_preferences.py`.
- `frontend/src/App.jsx`, `frontend/src/components/AuthScreen.jsx`, `frontend/src/components/CartPanel.jsx`, `frontend/src/render.test.jsx`.
- `README.md`, `ARCHITECTURE.md`.

## Files to create
- `backend/routers/group_orders.py`
- `backend/tests/test_group_orders.py`
- `frontend/src/components/GroupOrderPage.jsx`
- `frontend/src/group.js`
- `frontend/src/group.test.js`

## New dependencies
No new dependencies.

## Guardrails & Rules for implementation
- All business logic and M5 guardrails live strictly in `backend/services.py` (never duplicated in `mcp_server.py` or `/api/chat`).
- Never accept `user_id` as an MCP tool argument or REST body field: always resolve it from the Bearer token.
- Reuse the existing codes (`ALLERGEN_VIOLATION`, `DIET_VIOLATION`, `RESTAURANT_CLOSED`, `BUDGET_EXCEEDED`, `INVALID_CONFIRMATION_ID`, `CROSS_RESTAURANT_CONFLICT`, `HIGH_VALUE_RECONFIRM_REQUIRED`, `OUT_OF_DELIVERY_AREA`, `NOT_CANCELLABLE`). Add `GroupErrorCode`: `GROUP_NOT_FOUND` (404, also for non-members), `NOT_GROUP_HOST` (403), `GROUP_NOT_OPEN` (409, wrong status or expired), `GROUP_FULL` (409).
- `place_group_order` must never succeed without a valid, unexpired confirmation id from `preview_group_order`.
- Claim the confirmation and move `LOCKED` -> `PLACED` with conditional updates in one transaction, so two calls place one order.
- Make `code` with `secrets.token_urlsafe(16)`. Never log it.
- Keep SQLAlchemy models compatible with both SQLite and Supabase PostgreSQL (`postgresql://`).
- Never use `print()` on stdout in MCP code paths: use Python `logging`.
- Restaurant, dish and member names pass through `sanitize_text`.
- Do not change `backend/evals/` scoring or cases.

## Definition of done
- [ ] `pytest backend/tests` and the frontend tests pass.
- [ ] Two users join by one code, each adds a dish, and the host's view shows both with correct `my_total` and `total`.
- [ ] A friend with a peanut allergy gets `ALLERGEN_VIOLATION` adding a peanut dish; the host without it can add the same dish.
- [ ] A Jain friend gets `DIET_VIOLATION` adding a non-Jain dish.
- [ ] A friend who adds an allergen to their profile after adding the dish blocks preview until the item is removed.
- [ ] A dish from another restaurant gets `CROSS_RESTAURANT_CONFLICT`; a closed restaurant gets `RESTAURANT_CLOSED`.
- [ ] After preview, a friend's edit gets `GROUP_NOT_OPEN`; after unlock it works and the old confirmation id gets `INVALID_CONFIRMATION_ID`.
- [ ] A friend calling preview or place gets `NOT_GROUP_HOST`; a non-member viewing gets `GROUP_NOT_FOUND`.
- [ ] Solo confirmation ids are rejected by `place_group_order`, and group ids by `place_order`.
- [ ] A group total above ₹2,000 needs two place calls.
- [ ] Two place calls with one confirmation create one order.
- [ ] An expired group rejects join, edit, preview and place.
- [ ] No friend-facing response contains another member's email, address, diet or allergens; an injected instruction in a member name is stripped.
- [ ] The host's preferences after a group order list only the host's own dishes.
- [ ] MCP Inspector lists the seven group tools with typed schemas; the Genie model is offered none of them.
- [ ] UI: the link opened in a private window leads through signup into the group, and the host sees the friend's dish within 5 seconds.
