# Plan: Order Status Simulator (spec 03a)

## Context
`place_order` creates orders that stay at `PLACED` forever; `backend/services.py:953` still has `TODO: track_order, cancel_order`. M2 needs a simulated lifecycle, and the later MCP tools need the two service functions. Spec: `.claude/specs/03a-order-status-simulator.md`.

Outcome: status is computed from the order's age when read, then saved (no background worker), with track and cancel available over REST. No schema, frontend or dependency changes.

## Steps

### 0. Save this plan in the project
Copy it to `.claude/plans/03a-order-status-simulator.md`, where the `build-feature` skill and earlier steps keep plans.

### 1. `backend/config.py`, `.env.example`
- `order_step_seconds: int = Field(30, gt=0)` (import `Field` from pydantic).
- `.env.example`: `ORDER_STEP_SECONDS=30`.

### 2. `backend/schemas.py`
```python
class TrackOut(OrderOut):
    cancellable: bool
    next_status: str | None
    next_status_in_seconds: int | None
```

### 3. `backend/services.py`
- Add `ORDER_NOT_FOUND` to `CatalogErrorCode`; import `TrackOut`.
- Replace the `TODO` with a lifecycle section (keep `ORDER_PLACED`, used by `place_order`):

```python
ORDER_CANCELLED = "CANCELLED"
_LIFECYCLE = (ORDER_PLACED, "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
_CANCELLABLE = _LIFECYCLE[:2]
```

| Function | Behaviour |
|---|---|
| `_status_at(created_at, now)` | Pure: `_LIFECYCLE[clamp(elapsed // step, 0, 4)]` |
| `_current_status(order, now)` | `CANCELLED` if stored so; otherwise the later of stored and computed |
| `_find_order(db, user, order_id)` | Always filters on `user.id`. `None` means newest (`id` descending). An id outside `1.._MAX_INT` or no row raises `ORDER_NOT_FOUND`, one message for every case |
| `_track_out(order, now)` | `TrackOut(**_order_out(order).model_dump(), ...)`; seconds = `ceil((index + 1) * step - elapsed)`; both `next_*` are `None` for `DELIVERED` and `CANCELLED` |
| `track_order(db, user, order_id=None)` | Find, compute; if advanced, `UPDATE ... WHERE id = ? AND status = <old stored>`, commit; return `_track_out` |
| `cancel_order(db, user, order_id)` | See below |

`cancel_order`:
1. Find the order; if `_current_status` is not in `_CANCELLABLE`, raise `NOT_CANCELLABLE`.
2. `UPDATE ... SET status = CANCELLED WHERE id = ? AND status IN _CANCELLABLE`.
3. If `rowcount != 1`, roll back and raise `NOT_CANCELLABLE` (another call got there first).
4. Commit, log the order id only, return `_track_out`.

Matching on the old status in `track_order` means a stale read can neither revive a cancelled order nor move a status backwards. This follows the conditional-claim pattern in `place_order`.

Reuse: `_now`, `_order_out` (already sanitizes names), `_MAX_INT`, `ServiceError`.

### 4. `backend/routers/cart.py`
On `orders_router`, each a one-line call with `get_current_user` and `get_db`, `response_model=schemas.TrackOut`:
- `GET /latest` (declared first)
- `GET /{order_id}` (`order_id: int`)
- `POST /{order_id}/cancel`

### 5. `backend/main.py`
Add to `_STATUS`: `CatalogErrorCode.ORDER_NOT_FOUND: 404`, `ErrorCode.NOT_CANCELLABLE: 409`.

### 6. `backend/tests/test_orders.py`
Reuse fixtures and helpers: `sessions`, `client`, `auth` from `test_search.py`; `ready`, `place`, `code` from `test_cart.py`.

Helper `age(sessions, order_id, steps)` sets `created_at = services._now() - timedelta(seconds=steps * step + 1)`. No `sleep`.

Cases, one per Definition of done item:
- new order: `PLACED`, cancellable, next `ACCEPTED`
- parametrized ages 1 to 4: expected status, stored row matches
- `DELIVERED`: both `next_*` null
- larger step (`monkeypatch` on `services.settings`) does not move status backwards
- cancel at `PLACED` and `ACCEPTED`, stays `CANCELLED` after ageing
- `NOT_CANCELLABLE`: `PREPARING` and later, second cancel, stale stored `PLACED` on an old order
- `latest` returns the newer of two orders
- `ORDER_NOT_FOUND`: other user's order (track and cancel, row unchanged), unknown id, oversized id, `latest` with none
- 401 `INVALID_TOKEN` on all three routes
- `Settings(order_step_seconds=0)` raises `ValidationError`

## Verification
1. `pytest backend/tests` — new and existing tests pass.
2. Live run: seed `twiggy.db` if needed, start `uvicorn backend.main:app` with `ORDER_STEP_SECONDS=5`, then over HTTP: get an eval token, add `D0001`, preview, place, poll `/api/orders/latest` through to `DELIVERED`; place a second order and cancel it. Stop the server afterwards.

## Out of scope
MCP tools, frontend tracking screen, order history list.
