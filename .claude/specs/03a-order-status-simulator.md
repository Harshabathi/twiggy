# Spec: Order Status Simulator

## Overview
Drives placed orders through `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`, and adds tracking and cancellation to `backend/services.py` with thin REST routes. Completes the order lifecycle in **M2** and builds the service functions behind the `track_order` and `cancel_order` tools of **M3** and **M4**. It comes now because `place_order` exists but every order stays at `PLACED`.

The simulator is computed from elapsed time, not run as a background job: an order's status is derived from `created_at` whenever the order is read, then saved. It needs no worker process, survives restarts and can be tested without sleeping.

## Depends on
- 02 Auth and Eval Token (`get_current_user`).
- 02b Guardrails and Sanitizer (`sanitize_text`).
- 02d Cart and Checkout (`Order`, `OrderItem`, `place_order`, `_order_out`).

## Endpoints & MCP Tools
- REST: `GET /api/orders/latest` — status of the user's most recent order — bearer-token
- REST: `GET /api/orders/{order_id}` — status of one order — bearer-token
- REST: `POST /api/orders/{order_id}/cancel` — cancel an order, no body — bearer-token
- No MCP tools in this step. The MCP spec wraps the functions below, reusing `TrackOut`.

Service functions (`user` always comes from the token):
- `track_order(db, user, order_id=None) -> TrackOut` — `None` means the most recent order ("where's my food?")
- `cancel_order(db, user, order_id) -> TrackOut`

`TrackOut` is `OrderOut` plus:

| Field | Meaning |
|---|---|
| `cancellable: bool` | `cancel_order` would succeed now |
| `next_status: str \| None` | `None` once `DELIVERED` or `CANCELLED` |
| `next_status_in_seconds: int \| None` | Rounded up; `None` with no next status |

### Lifecycle rules
With `step = order_step_seconds` (default 30) and `elapsed = now - created_at`:

| Elapsed | Status | Cancellable |
|---|---|---|
| below 1 × step | `PLACED` | yes |
| from 1 × step | `ACCEPTED` | yes |
| from 2 × step | `PREPARING` | no |
| from 3 × step | `OUT_FOR_DELIVERY` | no |
| from 4 × step | `DELIVERED` | no |
| after a cancel | `CANCELLED` | no |

- A pure function `_status_at(created_at, now)` computes the status.
- Status never goes backwards: use the later of the stored and computed status (the step setting may change between restarts).
- `CANCELLED` is final. The save uses a conditional update that leaves cancelled rows alone, so a `track_order` running beside a cancel cannot revive the order.
- The timings are a demo clock, unrelated to the delivery `eta_min`.
- A restaurant closing after an order is placed does not affect that order.

### Cancel rules
- Allowed only while the computed status is `PLACED` or `ACCEPTED`. Anything else, including an already cancelled order, raises `NOT_CANCELLABLE`.
- The time check uses the computed status, never the stored one, which may be stale.
- Cancelling does not refill the cart, and the used confirmation id stays used.

### Unknown orders
An unknown `order_id`, another user's order, and `latest` with no orders all raise `ORDER_NOT_FOUND` with the same message.

## Database changes
No database changes. Verified against `backend/models.py`: `Order.status` is `String(20)`, which fits `OUT_FOR_DELIVERY` and `CANCELLED`, and `Order.created_at` is the simulator's clock. No new column, so an existing `twiggy.db` keeps working.

## Frontend components
No frontend changes.

## Files to change
- `backend/services.py` — status constants, `_status_at`, `track_order`, `cancel_order`, `ORDER_NOT_FOUND` in `CatalogErrorCode`; remove the `TODO`.
- `backend/schemas.py` — `TrackOut`.
- `backend/routers/cart.py` — the three routes on `orders_router`; declare `latest` before `{order_id}`.
- `backend/main.py` — HTTP statuses for `ORDER_NOT_FOUND` and `NOT_CANCELLABLE`.
- `backend/config.py` — `order_step_seconds: int = Field(30, gt=0)`.
- `.env.example` — `ORDER_STEP_SECONDS=30`.


## Files to create
- `backend/tests/test_orders.py` — move an order through time by editing its `created_at`; no `sleep`.

## New dependencies
No new dependencies.

## Guardrails & Rules for implementation
- All business logic and M5 guardrails live strictly in `backend/services.py` (never duplicated in `mcp_server.py` or `/api/chat`); routers only parse and call.
- Never accept `user_id` as an MCP tool argument — always resolve it from the Bearer token. Every order query filters on that user.
- Structured error codes: `NOT_CANCELLABLE` (409) and the new `ORDER_NOT_FOUND` (404, in `CatalogErrorCode`).
- No route takes a status or timestamp from the caller.
- Restaurant name and item names returned stay sanitized (reuse `_order_out`).
- Keep SQLAlchemy models compatible with both SQLite and Supabase PostgreSQL (`postgresql://`).
- Never use `print()` on stdout in MCP code paths — use Python `logging`. Never log addresses.

## Definition of done
- [ ] A newly placed order tracks as `PLACED`, `cancellable: true`, `next_status: "ACCEPTED"`.
- [ ] With `created_at` moved back 1, 2, 3 and 4 steps, it tracks as `ACCEPTED`, `PREPARING`, `OUT_FOR_DELIVERY` and `DELIVERED`, and the row in `orders` matches.
- [ ] A `DELIVERED` order has `next_status` and `next_status_in_seconds` of `null`.
- [ ] A larger `order_step_seconds` does not move a saved status backwards.
- [ ] Cancel succeeds at `PLACED` and `ACCEPTED`; the order then stays `CANCELLED` however much time passes.
- [ ] Cancel raises `NOT_CANCELLABLE` (409) at `PREPARING` and later, on a second cancel, and on an old order whose stored status is still `PLACED`.
- [ ] `latest` returns the newest of two orders.
- [ ] Another user's order, an unknown id, and `latest` with no orders return 404 `ORDER_NOT_FOUND`.
- [ ] All three routes return 401 `INVALID_TOKEN` without a token.
- [ ] `ORDER_STEP_SECONDS=0` stops the app at startup.
- [ ] `pytest backend/tests` passes, including the existing tests.
