# Spec: Search and Menu Service

## Overview
Adds restaurant search and menu lookup to `backend/services.py`, with thin REST routes. Covers the search and menu part of **M2** and applies **M5** to every result: unsafe dishes are filtered or flagged for the signed-in user, and restaurant text is sanitized. It comes now because the MCP tools `search_restaurants` and `get_menu` (M3) will wrap these same functions, and carts need them to pick dishes. This is the first caller of the 02b guardrails.

## Depends on
- 01 Seed Data.
- 02 Auth and Eval Token (`get_current_user`, user location, diet, allergens, budget).
- 02b Guardrails and Sanitizer (`dish_violations`, `sanitize_text`, `calculate_eta`).

## Endpoints & MCP Tools
- REST: `GET /api/restaurants` — search; query parameters are the filters below — bearer-token
- REST: `GET /api/restaurants/{restaurant_id}/menu` — menu with per-dish safety flags and ETA — bearer-token
- No MCP tools in this step.

Service functions, both returning Pydantic models that the MCP server will reuse as output schemas:
- `search_restaurants(db, user, filters) -> SearchOut`
- `get_menu(db, user, restaurant_id) -> MenuOut`

### Search filters
All optional.

| Filter | Default | Meaning |
|---|---|---|
| `city` | user's city | Case-insensitive |
| `cuisine` | none | Case-insensitive exact match |
| `query` | none | Case-insensitive substring of a dish name or restaurant name |
| `veg_only` | `false` | Only `veg` dishes. It can narrow the user's diet, never widen it |
| `max_price` | user's `budget` | Highest price of a single dish, in rupees |
| `min_rating` | none | Restaurant rating, 0 to 5 |
| `min_spice` | none | Dish `spice_level`, 0 to 5 |
| `max_eta_min` | none | Highest delivery ETA in minutes |
| `sort` | `rating` | `rating` (highest first), `eta` or `price` (lowest first) |
| `limit` | 10 | Restaurants returned, 1 to 50 |

### Search behaviour
- A restaurant is returned only if it is open and has at least one dish that is safe for the user **and** passes every dish filter.
- Each result has `id`, `name`, `cuisine`, `city`, `rating`, `price_band`, `eta_min` (lowest among its matching dishes), `description` and up to 5 `matching_dishes`.
- Matching dishes are ordered by rating, or by ETA or price when that is the sort. Ties are broken by id, so results are repeatable.
- `hidden_unsafe_matches` counts dishes that passed the filters but were removed for diet or allergens, so an assistant can explain a refusal and offer alternatives.
- No match returns an empty list, not an error.

### Menu behaviour
- Returns **all** dishes, each with `safe`, `violations` and `eta_min`, so an assistant can say why a dish is unavailable. Safe dishes come first.
- A closed restaurant's menu is viewable, with `is_open: false`.
- An unknown id raises `RESTAURANT_NOT_FOUND` (404).

### Delivery ETA
`calculate_eta` with the dish's `prep_minutes` and the restaurant's coordinates. The origin is the user's `lat`/`lng`. If the searched city differs from the user's city, it is that city's centroid.

### City names
Extend `_normalize_city` to map `Bangalore` → Bengaluru, `Bombay` → Mumbai, `New Delhi` → Delhi, `Madras` → Chennai and `Poona` → Pune. This also applies to profiles.

## Database changes
No database changes (verified against `backend/models.py`; `city` and `cuisine` are already indexed).

## Frontend components
No frontend changes.

## Files to change
- `backend/services.py` — search, menu, city aliases, `CatalogErrorCode.RESTAURANT_NOT_FOUND`.
- `backend/schemas.py` — `SearchFilters`, `SearchOut`, `RestaurantResult`, `DishOut`, `MenuOut`.
- `backend/main.py` — include the router; map `RESTAURANT_NOT_FOUND` to 404.

## Files to create
- `backend/routers/restaurants.py`
- `backend/tests/test_search.py`

## New dependencies
No new dependencies.

## Guardrails & Rules for implementation
- All business logic and M5 guardrails live strictly in `backend/services.py` (never duplicated in `mcp_server.py` or `/api/chat`); routers only parse and call.
- Never accept `user_id` as an MCP tool argument — always resolve it from the Bearer token. No filter can name a user, or override diet or allergens.
- Decide safety only with `dish_violations`; do not re-implement the rules.
- Every restaurant-supplied string in a response (restaurant name, cuisine, description, dish name) goes through `sanitize_text`.
- Validate filter ranges in `services.py` and raise `VALIDATION_ERROR`, so MCP and REST behave the same.
- Use the existing structured error codes; the one addition is `RESTAURANT_NOT_FOUND`, in a separate enum.
- Filter allergens in Python, not with database-specific JSON queries. Keep queries compatible with SQLite and Supabase PostgreSQL (`postgresql://`).
- Load a city's restaurants and dishes without one query per restaurant.
- Never use `print()` on stdout in MCP code paths — use Python `logging`.
- No carts or orders in this step. `open_hours` is not enforced.

## Definition of done
- [ ] `GET /api/restaurants` and the menu route return 401 `INVALID_TOKEN` without a token.
- [ ] For a `veg`, peanut-allergic Bengaluru user, `R001`'s menu lists 25 dishes, 18 of them `safe`, and no safe dish is egg, nonveg or contains peanut.
- [ ] Search results for that user contain only safe dishes, only open restaurants and only Bengaluru.
- [ ] With budget 400 and no `max_price`, no matching dish costs more than 400; `max_price=200` lowers the cap.
- [ ] `min_spice=3&max_price=300&max_eta_min=30` returns only dishes meeting all three.
- [ ] `veg_only=true` for a `nonveg` user returns only veg dishes; no parameter returns egg or nonveg dishes to a `veg` user.
- [ ] A query matching only dishes the user cannot eat returns no results and a non-zero `hidden_unsafe_matches`.
- [ ] A closed restaurant never appears in search; its menu shows `is_open: false`.
- [ ] No response contains the injected text from R023, R041, R058, R096, R111 or R118.
- [ ] `city=bangalore` gives the same results as `city=Bengaluru`.
- [ ] Invalid filters (`limit=0`, `min_rating=9`, `max_price=-1`) return 422 `VALIDATION_ERROR`.
- [ ] An unknown restaurant id returns 404 `RESTAURANT_NOT_FOUND`.
- [ ] Two identical searches return identical results.
- [ ] `pytest backend/tests` passes, including the existing tests.
