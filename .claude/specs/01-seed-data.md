# Spec: Seed Data in Database

## Overview
Loads the provided dataset (`backend/dataset/restaurants.json`, `dishes.json`) into the database so every later feature (search, menus, carts, guardrails, evals) has real data: 120 restaurants across 6 cities and 3,000 dishes. Foundation for M2 (Commerce API) and the data M5 guardrails check against (diet, allergens, `is_open`). Ids (R001–R120, D0001–D3000) are preserved because automated tests reference them. `intents.json` is eval input for M6 and is deliberately NOT seeded.

## Depends on
Project scaffold: `backend/config.py`, `backend/database.py`, `requirements.txt`.

## Endpoints & MCP Tools
No new endpoints or MCP tools.

## Database changes
- `restaurants`: `id` (PK, str), `name`, `city` (indexed), `cuisine` (indexed), `description`, `lat`, `lng`, `rating`, `open_hours`, `is_open`, `price_band`.
- `dishes`: `id` (PK, str), `restaurant_id` (FK → restaurants.id, indexed), `name`, `veg_type` (veg|egg|nonveg), `jain_friendly`, `spice_level`, `allergens` (JSON list), `price` (int, rupees), `prep_minutes`, `rating`.
- Uses generic `JSON` type, valid on SQLite and PostgreSQL.
- Not included yet: User, Cart, Order, Confirmation tables (later specs).

## Frontend components
No frontend changes.

## Files to change
- `backend/models.py` — add `Restaurant` and `Dish`.

## Files to create
- `backend/seed.py` — idempotent seeder, run with `python -m backend.seed`.

## New dependencies
No new dependencies.

## Guardrails & Rules for implementation
- All business logic and M5 guardrails live strictly in `backend/services.py`; seeding contains none.
- Never accept `user_id` as an MCP tool argument — always resolve it from the Bearer token.
- Structured error codes (`ALLERGEN_VIOLATION`, `DIET_VIOLATION`, `RESTAURANT_CLOSED`, `BUDGET_EXCEEDED`, `INVALID_CONFIRMATION_ID`, `CROSS_RESTAURANT_CONFLICT`, `HIGH_VALUE_RECONFIRM_REQUIRED`, `NOT_CANCELLABLE`) are not touched here.
- Keep models compatible with SQLite and Supabase PostgreSQL (`postgresql://`); no SQLite-only types.
- Use `logging`, not `print()`.
- Seeding must be idempotent (upsert by id) and insert restaurants before dishes (FK).
- Keep ids exactly as in the dataset. Treat `description` as untrusted data (some contain prompt injections); store verbatim, never interpret.
- Read JSON files only; source of truth is `backend/dataset/`.

## Definition of done
- [ ] `python -m backend.seed` exits 0 and logs "Seeded 120 restaurants and 3000 dishes".
- [ ] Running it a second time leaves counts unchanged (120 / 3000).
- [ ] `select count(*) from restaurants where is_open=0` returns 9.
- [ ] Dish `D0003` has `allergens == ["gluten","tree_nut"]`; a dish with no allergens has `[]`.
- [ ] Every dish's `restaurant_id` exists in `restaurants` (25 dishes per restaurant).
- [ ] `get_menu`-style query on `R001` returns 25 dishes including `D0001`.
- [ ] `intents.json` is not loaded by the seeder. 
