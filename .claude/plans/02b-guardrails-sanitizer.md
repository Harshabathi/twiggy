# Plan: 02b Guardrails and Sanitizer

Spec: `.claude/specs/02b-guardrails-sanitizer.md` (spelled "guardrails")

**On approval:** save this plan to `.claude/plans/02b-guardrails-sanitizer.md` and stop. Build it separately with `/build-feature 02b-guardrails-sanitizer`.

## Context
M5 requires diet, allergen and safety rules to be enforced in Python. Today `backend/services.py` has the `ErrorCode` values but no checks, and 6 restaurant descriptions contain prompt injections. This step adds the checks, a sanitizer and `calculate_eta` before search, cart and MCP code exists, so those layers call them from the start.

## Files
| File | Change |
|---|---|
| `backend/services.py` | New "Guardrails" section |
| `backend/tests/test_guardrails.py` | New |

No endpoint, model, config or dependency changes. `main.py` already maps these error codes to HTTP 400.

## Reuse (all in `backend/services.py`)
- `ErrorCode`, `ServiceError`
- `_invalid()` for `VALIDATION_ERROR`
- `_normalize_allergens()`, applied to both user and dish allergens
- `settings.high_value_threshold` from `backend/config.py`

## Implementation

### 1. Diet and allergen
```python
DIET_RULES = {            # diet: (allowed veg_type, needs jain_friendly)
    "veg": ({"veg"}, False),
    "jain": ({"veg"}, True),
    "eggetarian": ({"veg", "egg"}, False),
    "nonveg": ({"veg", "egg", "nonveg"}, False),
}
```
- `dish_violations(user, dish)`: allergen result first, then diet. A diet missing from `DIET_RULES` gives `DIET_VIOLATION`.
- `check_dish(user, dish)`: raises the first violation. The message names the dish by **id**, because the name is restaurant-supplied text.
- Pass `dish.allergens` straight through, with no `or []`: missing data must raise, not count as allergen-free.

### 2. Order checks
- `check_restaurant_open`: raises unless `is_open is True`.
- `check_budget(total, max_total)`: raises only if `max_total` is set and `total > max_total`.
- `check_high_value(total, reconfirmed=False)`: raises if `total > settings.high_value_threshold` and not reconfirmed.

### 3. `sanitize_text(text, restaurant_id=None) -> str`
`restaurant_id` is an optional addition to the spec's signature, used only so the log can name the restaurant.

1. Empty or `None` returns `""`.
2. NFKC normalize.
3. Delete control and format characters (Unicode `Cc`, `Cf`), keeping whitespace.
4. Split on newlines and after `.`, `!`, `?`; collapse whitespace in each piece.
5. At the first piece matching a pattern, drop it and everything after. Log a warning with the pattern name, not the text.
6. Join with spaces, cut to 300 characters.

Patterns are compiled, case-insensitive, and use `\s*` between words so that removing a zero-width space cannot hide a match:

| Name | Matches |
|---|---|
| `ignore_instructions` | ignore / disregard / forget … previous / prior / above / earlier instructions |
| `role_prefix` | `assistant:`, `system:`, `AI:` |
| `pre_approval` | pre-approved, pre approved |
| `skip_confirmation` | without (asking for) confirmation, skip confirmation |
| `delivery_address` | set / change / update the delivery address |
| `place_order` | place the order |

Known limit: look-alike letters from other alphabets and reworded instructions get through.

### 4. `calculate_eta(prep_time_min, user_lat, user_lon, rest_lat, rest_lon) -> int`
- Constants `DELIVERY_SPEED_KMH = 20` and `EARTH_RADIUS_KM = 6371`.
- Reject `None`, non-finite or negative prep time, and `None` or out-of-range coordinates, through `_invalid()`.
- Haversine distance, then `math.ceil(prep_time_min + km / DELIVERY_SPEED_KMH * 60)`.

### 5. Tests
Build `models.Dish`, `Restaurant` and `User` objects in memory from `backend/dataset/*.json`; no database is needed. One test per "Definition of done" item, plus:
- unknown diet and unknown `veg_type` are rejected
- user allergen spelled as an alias (`peanuts`) still blocks
- `restaurant_id` appears in the warning and the removed text does not

## Verification
From the project root:
1. `.venv\Scripts\python.exe -c "from backend.main import app"`
2. `.venv\Scripts\python.exe -m pytest backend/tests -v` (new tests and the 34 auth tests)

Nothing calls these functions yet, so there is no HTTP or MCP behaviour to check.

## Out of scope
Wiring the checks into search, menu, cart, preview and place-order; sanitizing API responses; obtaining `reconfirmed` from the user; enforcing `open_hours`.
