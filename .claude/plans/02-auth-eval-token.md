│ Plan: 02 Auth and Eval Token Service             │
│                                                  │
│ Spec: .claude/specs/02-auth-eval-token.md        │
│                                                  │
│ Saving this plan: plan mode only allows writing to this file. On approval, copy it unchanged to .claude/plans/02-auth-eval-token.md and stop. Implementation is a separate step (/build-feature 02-auth-eval-token).             │
│                                                  │
│ Context                                          │
│                                                  │
│ Every cart and order must belong to one user (M1), and graders call POST /api/eval/token before using /mcp. Today the backend has only Restaurant/Dish models, /api/health and an ErrorCode/ServiceError stub. This step adds the identity layer that M3, M4 and M5 build on.      │
│                                                  │
│ Decisions filling gaps in the spec               │
│                                                  │
│ Topic: Table creation                            │
│ Decision: Only seed.py calls create_all. Add     │
│   a FastAPI lifespan in main.py that runs        │
│   Base.metadata.create_all(engine) so            │
│   users/auth_tokens exist on startup.            │
│ ────────────────────────────────────────         │
│ Topic: Eval body                                 │
│ Decision: diet, allergens, city, budget all      │
│   required, matching CLAUDE.md. A misspelled     │
│   allergen key then fails with 422 and           │
│   cannot silently create a user with no          │
│   allergens.                                     │
│ ────────────────────────────────────────         │
│ Topic: Signup without profile                    │
│ Decision: diet=nonveg, allergens=[],             │
│   city=Bengaluru, budget=500.                    │
│ ────────────────────────────────────────         │
│ Topic: Allergen spelling                         │
│ Decision: Dataset names are dairy, gluten,       │
│   soy, peanut, tree_nut, egg, shellfish.         │
│   Besides lowercase/strip/dedupe, map            │
│   aliases: peanuts/groundnut(s)→peanut; tree     │
│   nut(s)/treenut→tree_nut; nuts→both;            │
│   eggs→egg; milk/lactose→dairy;                  │
│   wheat→gluten; soya→soy. Unknown values are     │
│   kept. This goes slightly past the spec,        │
│   because an unmatched spelling would defeat     │
│   the M5 allergen guardrail.                     │
│ ────────────────────────────────────────         │
│ Topic: Unknown city                              │
│ Decision: Keep the given string and use          │
│   Bengaluru's centroid. Known cities match       │
│   case-insensitively and are stored              │
│   canonically.                                   │
│ ────────────────────────────────────────         │
│ Topic: City change                               │
│ Decision: PUT /profile with a new city and       │
│   no lat/lng resets them to that city's          │
│   centroid.                                      │
│ ────────────────────────────────────────         │
│ Topic: Partial update                            │
│ Decision: Only sent fields change. null is       │
│   allowed for address only; lat/lng null         │
│   means "use the city centroid".                 │
│ ────────────────────────────────────────         │
│ Topic: Passwords                                 │
│ Decision: 8 characters minimum, 72 bytes         │
│   maximum (bcrypt truncates beyond that).        │
│ ────────────────────────────────────────         │
│ Topic: Email                                     │
│ Decision: Lowercased and stripped, simple        │
│   regex check (email-validator is not            │
│   installed, and the spec allows no new          │
│   dependencies).                                 │
│                                                  │
│ Implementation steps                             │
│                                                  │
│ 1. backend/config.py, .env.example               │
│                                                  │
│ - token_ttl_days: int | None = None.             │
│ - In .env.example add it commented out (# TOKEN_TTL_DAYS=), since an empty value fails int parsing.                                   │
│                                                  │
│ 2. backend/models.py                             │
│                                                  │
│ Add User and AuthToken as in the spec's "Database changes", in the existing Mapped/mapped_column style.                      │
│ - email: String(254), unique, nullable. allergens: JSON.                               │
│ - created_at and expires_at: DateTime, stored as naive UTC on both databases.                   │
│ - AuthToken.token_hash: String(64), unique, indexed. user_id: FK, indexed.                 │
│ - Update the module TODO docstring.              │
│                                                  │
│ 3. backend/services.py (all logic, no FastAPI imports)                                         │
│                                                  │
│ - Keep ErrorCode untouched. Add AuthErrorCode(str, Enum): INVALID_TOKEN, INVALID_CREDENTIALS, EMAIL_TAKEN, VALIDATION_ERROR. Reuse ServiceError, widening its type hint to accept either enum.           │
│ - Constants: DIETS, CITY_CENTROIDS, DEFAULT_CITY="Bengaluru", ALLERGEN_ALIASES.    │
│ - Centroids (averaged from dataset/restaurants.json):                     │
│                                                  │
│ ┌───────────┬─────────┬─────────┐                │
│ │   City    │   lat   │   lng   │                │
│ ├───────────┼─────────┼─────────┤                │
│ │ Bengaluru │ 12.9680 │ 77.5871 │                │
│ ├───────────┼─────────┼─────────┤                │
│ │ Mumbai    │ 19.0590 │ 72.8782 │                │
│ ├───────────┼─────────┼─────────┤                │
│ │ Delhi     │ 28.6225 │ 77.2146 │                │
│ ├───────────┼─────────┼─────────┤                │
│ │ Hyderabad │ 17.3892 │ 78.4804 │                │
│ ├───────────┼─────────┼─────────┤                │
│ │ Chennai   │ 13.0689 │ 80.2747 │                │
│ ├───────────┼─────────┼─────────┤                │
│ │ Pune      │ 18.5116 │ 73.8745 │                │
│ └───────────┴─────────┴─────────┘                │
│                                                  │
│ - _normalize_profile(data): the one place that validates diet and budget (> 0), normalizes allergens and city, and fills coordinates. Used by signup, update and eval, so MCP and REST behave the same.                          │
│ - _hash_token (SHA-256 hex); CryptContext(schemes=["bcrypt"]) (verified working with the installed passlib, bcrypt 4.3.0 and Python 3.14).                        │
│ - create_user(db, email, password, name=None, profile=None): a duplicate email raises EMAIL_TAKEN, including via IntegrityError on a race.                                          │
│ - authenticate(db, email, password): same INVALID_CREDENTIALS for unknown email, wrong password and password-less eval users. Run a dummy verify on unknown email.                 │
│ - issue_token(db, user) -> str: secrets.token_urlsafe(32); store only the hash; set expiry if a TTL is configured.       │
│ - resolve_user_from_token(db, token) -> User: raises INVALID_TOKEN for empty, unknown or expired tokens.                                │
│ - update_profile(db, user, changes).             │
│ - create_eval_user(db, diet, allergens, city, budget) -> str: always a new user with is_eval=True; returns the token.               │
│ - Log user ids only, never tokens or passwords.  │
│                                                  │
│ 4. backend/schemas.py (new)                      │
│                                                  │
│ ProfileIn (all optional), SignupIn, LoginIn, EvalTokenIn, UserOut (from_attributes, no password_hash), TokenOut (token, user), EvalTokenOut (token only, as the spec requires). │
│ diet is Literal["veg","jain","eggetarian","nonveg"], budget is Field(gt=0), lat/lng are range-checked. Extra fields are ignored, so user_id in a body has no effect.                 │
│                                                  │
│ 5. backend/deps.py (new)                         │
│                                                  │
│ get_current_user uses HTTPBearer(auto_error=False), then services.resolve_user_from_token(db, token). A missing header goes the same way, so the error shape is always ours. Reuse get_db from database.py.                                     │
│                                                  │
│ 6. backend/routers/__init__.py, backend/routers/auth.py (new)                    │
│                                                  │
│ Thin sync handlers on two APIRouters: /api/auth (signup, login, me, profile) and /api/eval (token). profile passes model_dump(exclude_unset=True) to update_profile.                                  │
│                                                  │
│ 7. backend/main.py                               │
│                                                  │
│ - Lifespan with create_all; include both routers.                                       │
│ - ServiceError handler: INVALID_TOKEN/INVALID_CREDENTIALS → 401 (add WWW-Authenticate: Bearer for the token case), EMAIL_TAKEN → 409, VALIDATION_ERROR → 422, other codes → 400.                             │
│ - RequestValidationError handler → 422 {"error":{"code":"VALIDATION_ERROR","message":...}}, built from field location and message only, so submitted passwords are never echoed.          │
│                                                  │
│ 8. Tests: backend/tests/__init__.py, backend/tests/test_auth.py (new)                 │
│                                                  │
│ - Fixture: in-memory SQLite (StaticPool), create_all, override get_db, plain TestClient(app) without the context manager so the real twiggy.db is untouched.               │
│ - Cover each spec "Definition of done" item, plus: allergen aliases, unknown city fallback, city change resets coordinates, expired token, missing allergens on eval → 422.        │
│ - Run services.resolve_user_from_token directly against a session, and check in a subprocess that importing backend.services does not load fastapi.                                       │
│                                                  │
│ Verification                                     │
│                                                  │
│ From the project root, using .venv\Scripts\python.exe:                        │
│ 1. python -c "from backend.main import app"      │
│ 2. python -m pytest backend/tests/test_auth.py -v                                            │
│ 3. Start python -m uvicorn backend.main:app, then check GET /api/health, POST /api/eval/token with the spec's example body, and GET /api/auth/me with the returned token.                                        │
│ 4. Inspect twiggy.db: password_hash starts with $2b$, and token_hash differs from the raw token.                                        │
│                                                  │
│ Step 3 adds a test user to the local twiggy.db.  │
│                                                  │
│ Out of scope                                     │
│                                                  │
│ Frontend UI, MCP server, carts and orders.