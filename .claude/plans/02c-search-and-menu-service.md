# Plan: 02c Search and Menu Service

Spec: `.claude/specs/02c-search-and-menu-service.md`

**On approval:** save this plan to `.claude/plans/02c-search-and-menu-service.md` and stop. Build it separately with `/build-feature 02c-search-and-menu-service`.

## Context
The MCP tools `search_restaurants` and `get_menu` (M3) and the carts that follow need one shared search and menu layer (M2). The 02b guardrails exist but nothing calls them yet. This step is their first caller, so every dish returned is checked for the signed-in user and every restaurant string is sanitized.

## Files
| File | Change |
|---|---|
| `backend/services.py` | Search, menu, city aliases, `CatalogErrorCode` |
| `backend/schemas.py` | Five new models |
| `backend/routers/restaurants.py` | New, two GET routes |
| `backend/main.py` | Include router, map 404 |
| `backend/tests/test_search.py` | New |

No model, config or dependency changes.

## Reuse
- `services.py`: `dish_violations`, `sanitize_text`, `calculate_eta`, `_normalize_city`, `_invalid`, `ServiceError`, `CITY_CENTROIDS`
- `deps.py`: `get_current_user`; `database.py`: `get_db`
- `routers/auth.py`: the thin-handler pattern

## Implementation

### 1. `schemas.py`
| Model | Fields |
|---|---|
| `SearchFilters` | `city, cuisine, query, veg_only=False, max_price, min_rating, min_spice, max_eta_min, sort="rating", limit=10` |
| `DishOut` | `id, name, price, veg_type, jain_friendly, spice_level, allergens, rating, prep_minutes, eta_min, safe, violations: list[str]` |
| `RestaurantResult` | `id, name, cuisine, city, rating, price_band, eta_min, description, matching_dishes` |
| `SearchOut` | `restaurants, hidden_unsafe_matches` |
| `MenuOut` | `restaurant_id, name, cuisine, city, rating, price_band, description, is_open, dishes` |

`SearchFilters` carries no range constraints. Ranges are checked in `services.py`, so REST and MCP raise the same `VALIDATION_ERROR`.

### 2. `services.py`
- `CatalogErrorCode.RESTAURANT_NOT_FOUND`; add it to the `ServiceError` type hint.
- `CITY_ALIASES` (bangalore, bombay, new delhi, madras, poona), applied inside `_normalize_city`, so profiles get it too.
- `_validate_filters`: `max_price > 0`, `min_rating` 0–5, `min_spice` 0–5, `max_eta_min > 0`, `limit` 1–50, `sort` one of `rating|eta|price`.
- `_eta_origin(user, city)`: the user's `lat`/`lng` if `city` is their city, otherwise that city's centroid.
- `_dish_out(user, restaurant, dish, origin)`: the only builder of `DishOut`. It calls `dish_violations`, `calculate_eta` and `sanitize_text`.

`search_restaurants(db, user, filters)`:
1. City is `filters.city`, or the user's city when blank; both go through `_normalize_city`. Price cap is `max_price`, or `user.budget`.
2. One query with `selectinload(Restaurant.dishes)` for open restaurants in that city (case-insensitive).
3. Filter restaurants by `cuisine` and `min_rating`.
4. A dish passes if it meets price, spice, `veg_only`, `query` and ETA. `query` matches the sanitized dish name, or any dish when the restaurant name matches.
5. Passing dishes with violations only add to `hidden_unsafe_matches`, which is counted before `limit`.
6. Sort as below, keep 5 dishes per restaurant and `limit` restaurants. `eta_min` is taken over all matching dishes.

| `sort` | Dishes by | Restaurants by |
|---|---|---|
| `rating` | rating high, id | rating high, id |
| `eta` | ETA low, id | `eta_min`, id |
| `price` | price low, id | cheapest matching dish, id |

`get_menu(db, user, restaurant_id)`: unknown id raises `RESTAURANT_NOT_FOUND`. Returns every dish, safe ones first, then by id. ETA uses `_eta_origin(user, restaurant.city)`, the same rule as search. Closed restaurants are shown with `is_open: false`.

### 3. Router and `main.py`
- `GET /api/restaurants` takes `Annotated[SearchFilters, Query()]`; `GET /api/restaurants/{restaurant_id}/menu`. Both depend on `get_current_user`.
- Include the router and add `RESTAURANT_NOT_FOUND: 404` to `_STATUS`.

### 4. Tests
Module-scoped in-memory SQLite seeded from `backend/dataset/*.json`, with `get_db` overridden and users made through `/api/eval/token`. One test per "Definition of done" item, plus:
- each sort order, and `limit`
- every alias, including on the profile
- ETA uses the centroid when searching another city

## Known behaviour that follows the spec
- A `query` that matches a restaurant name ("dosa" → "Dosa Junction 7") lists any of its dishes, not only dosas.
- For a restaurant in another city, ETA is measured from that city's centre, not the user's address. Cart and order specs must reject or re-check cross-city delivery.

## Verification
From the project root:
1. `.venv\Scripts\python.exe -c "from backend.main import app"`
2. `.venv\Scripts\python.exe -m pytest backend/tests -v`
3. Start uvicorn on a spare port, get an eval token, call both routes against `twiggy.db`, then stop the server. This adds one eval user to `twiggy.db`.

## Out of scope
MCP tools, carts, orders, frontend, `open_hours`.
