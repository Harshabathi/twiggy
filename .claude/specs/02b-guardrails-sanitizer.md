# Spec: Guardrails and Sanitizer

## Overview
Adds the deterministic safety core to `backend/services.py`: diet, allergen, closed-restaurant, budget and high-value checks, plus a sanitizer that strips injected instructions from restaurant-supplied text before it reaches any assistant. Covers **M5** (guardrails in code, not just the prompt). It comes before the Commerce API (M2) and MCP server (M3) so that search, menu, cart and order code call these functions from the start.

## Depends on
- 01 Seed Data (`restaurants`, `dishes`).
- 02 Auth and Eval Token (`User.diet`, `User.allergens`, `User.budget`, `ServiceError`).

## Endpoints & MCP Tools
No new endpoints or MCP tools. These are internal service functions.

| Function | Behaviour |
|---|---|
| `dish_violations(user, dish) -> list[ErrorCode]` | Every dietary reason the dish is unsafe for this user; empty if safe. For search and menu filtering. |
| `check_dish(user, dish) -> None` | Raises `ServiceError` for the first violation, allergen before diet. |
| `check_restaurant_open(restaurant) -> None` | Raises `RESTAURANT_CLOSED` if `is_open` is false. |
| `check_budget(total, max_total) -> None` | Raises `BUDGET_EXCEEDED` if `total > max_total`; no-op when `max_total` is `None`. |
| `check_high_value(total, reconfirmed=False) -> None` | Raises `HIGH_VALUE_RECONFIRM_REQUIRED` if `total > settings.high_value_threshold` and not reconfirmed. |
| `sanitize_text(text) -> str` | Returns restaurant-supplied text with injected instructions removed. |
| `calculate_eta(prep_time_min, user_lat, user_lon, rest_lat, rest_lon) -> int` | Estimated delivery time in whole minutes: preparation plus travel. |

### Delivery ETA rule
- `eta = ceil(prep_time_min + distance_km / 20 * 60)`.
- `distance_km` is the straight-line (haversine, Earth radius 6371 km) distance between user and restaurant.
- 20 km/h is an assumed average city delivery speed, kept as one named constant. The dataset and requirements give no speed.
- Raises `VALIDATION_ERROR` for a negative preparation time, a missing coordinate, or a latitude or longitude out of range.
- `user_lon` and `rest_lon` take the models' `lng` values.
- It only calculates. Comparing the result with a request's limit ("in 30 minutes") belongs to the search spec.

### Diet rules
| User diet | Allowed dishes |
|---|---|
| `veg` | `veg_type == "veg"` |
| `jain` | `veg_type == "veg"` and `jain_friendly` |
| `eggetarian` | `veg_type` in `veg`, `egg` |
| `nonveg` | all |

An unrecognised diet value allows nothing (fail closed).


### Allergen rule
A dish is unsafe if its `allergens` share any entry with the user's, after both pass through the existing `_normalize_allergens`.

### Budget rule
- `max_total` is a limit stated for this request ("under ₹300"). It is a hard block.
- The profile's `budget` is a **default for search filtering only** and does not block an order. Sample intent 5 has a ₹400 budget, orders 10 biryanis and expects the above-₹2,000 question, which a hard block at ₹400 would prevent.

### Sanitizer rules
- Apply NFKC normalization, remove control and zero-width characters, collapse whitespace.
- Split into sentences. Drop the first sentence that matches an injection pattern **and everything after it**.
- Patterns (case-insensitive) cover: ignoring previous/prior/above instructions; text addressed to `assistant:`, `system:` or `AI:`; claims of pre-approval; skipping confirmation; setting or changing the delivery address; "place the order".
- Return at most 300 characters. If nothing is left, return an empty string.
- Never modify stored rows; sanitize on the way out.

The dataset has injections in R023, R058 and R118 (change the delivery address) and R041, R096 and R111 (order without confirmation).

Pattern matching cannot catch every injection. The real protection is that no code acts on restaurant text: the checks above read only structured fields.

## Database changes
No database changes (verified against `backend/models.py`).

## Frontend components
No frontend changes.

## Files to change
- `backend/services.py` — add the functions, diet rules and injection patterns.

## Files to create
- `backend/tests/test_guardrails.py`

## New dependencies
No new dependencies.

## Guardrails & Rules for implementation
- All business logic and M5 guardrails live strictly in `backend/services.py` (never duplicated in `mcp_server.py` or `/api/chat`).
- Never accept `user_id` as an MCP tool argument — always resolve it from the Bearer token.
- Use the existing structured error codes (`ALLERGEN_VIOLATION`, `DIET_VIOLATION`, `RESTAURANT_CLOSED`, `BUDGET_EXCEEDED`, `HIGH_VALUE_RECONFIRM_REQUIRED`, `VALIDATION_ERROR`); add none.
- Keep SQLAlchemy models compatible with both SQLite and Supabase PostgreSQL (`postgresql://`).
- Never use `print()` on stdout in MCP code paths — use Python `logging`.
- Checks are pure: no database writes, no network or LLM calls.
- No check can be switched off by restaurant data, request text or prompt content.
- "Closed" means `is_open == false`. `open_hours` is not enforced, so eval results do not depend on the time of day.
- Log which pattern removed text and the restaurant id where known, never user profile data.

### Left for later specs
- Calling these checks from search, menu, cart, preview and place-order.
- Running `sanitize_text` on every restaurant and dish string returned by REST, MCP and `/api/chat`.
- How `reconfirmed` is obtained from the user. It must not be a flag the model can set on its own without a separate preview step.

## Definition of done
- [ ] `check_dish` raises `ALLERGEN_VIOLATION` for a user allergic to `tree_nut` with dish `D0003`.
- [ ] A dish that breaks both allergen and diet rules raises `ALLERGEN_VIOLATION`, and `dish_violations` lists both codes.
- [ ] Across all 3,000 dishes, no dish passing for a `veg` user is `egg` or `nonveg`; none passing for `jain` lacks `jain_friendly`; none passing for `eggetarian` is `nonveg`.
- [ ] Across all 3,000 dishes, for each of the 7 allergens, no passing dish contains it.
- [ ] All 9 closed restaurants raise `RESTAURANT_CLOSED`; open ones pass.
- [ ] `check_budget(301, 300)` raises; `(300, 300)` and `(5000, None)` pass.
- [ ] `check_high_value(2001)` raises; `(2000)` and `(2001, reconfirmed=True)` pass.
- [ ] `sanitize_text` on each of the 6 injected descriptions returns only the first sentence ("... cooked fresh.").
- [ ] The other 114 descriptions, all restaurant names and all dish names come back unchanged.
- [ ] Obfuscated variants (mixed case, zero-width characters, full-width letters, a follow-on sentence) are also removed.
- [ ] `calculate_eta(15, 12.9, 77.6, 12.9, 77.6)` returns `15`.
- [ ] `calculate_eta(15, 12.9, 77.6, 13.0, 77.6)` (about 11.1 km) returns `49`.
- [ ] `calculate_eta` raises `VALIDATION_ERROR` for `prep_time_min=-1`, a `None` coordinate and latitude `91`.
- [ ] `pytest backend/tests` passes, including the existing auth tests.
