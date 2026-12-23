# Spec: Auth and Eval Token Service

## Overview
Adds users, signup/login, profile management and Bearer-token issuance, plus the public `POST /api/eval/token` endpoint that mints a fresh user with a given profile and returns a token. Covers **M1** (auth and profile: address, diet, allergens, default budget) and creates the identity layer that M3 (per-user MCP Bearer auth), M4 (Genie) and M5 (guardrails read the profile) all depend on. It exists now because every cart and order must belong to one user, and the automated graders obtain tokens through the eval endpoint before touching `/mcp`.

## Depends on
- 01 Seed Data (database, models base, `config.py`).

## Endpoints & MCP Tools
- REST: `POST /api/auth/signup` — body `{email, password, name?, profile?}`; creates user, returns `{token, user}` — public
- REST: `POST /api/auth/login` — body `{email, password}`; returns `{token, user}` — public
- REST: `GET /api/auth/me` — returns current user and profile — bearer-token
- REST: `PUT /api/auth/profile` — update `address`, `city`, `lat`, `lng`, `diet`, `allergens`, `budget` — bearer-token
- REST: `POST /api/eval/token` — body `{"diet": "veg"|"jain"|"eggetarian"|"nonveg", "allergens": [...], "city": "...", "budget": 500}`; creates a fresh user with that profile, returns `{"token": "..."}` — public
- Shared dependency `get_current_user` (FastAPI) and a reusable `resolve_user_from_token(db, token)` in `services.py` for the future MCP server. No MCP tools in this step.

## Database changes
Verified against `backend/models.py`: only `restaurants` and `dishes` exist.
- New `users`: `id` (int PK), `email` (unique, nullable for eval users), `password_hash` (nullable), `name`, `address` (str, nullable), `city` (str), `lat`, `lng` (float, nullable; defaulted from city centroid for eval users), `diet` (str: veg|jain|eggetarian|nonveg), `allergens` (JSON list, lowercase), `budget` (int, rupees), `is_eval` (bool), `created_at`.
- New `auth_tokens`: `id` PK, `user_id` FK → users.id (indexed), `token_hash` (unique, indexed; SHA-256 of the opaque token, raw token never stored), `created_at`, `expires_at` (nullable).
- Generic types only (`JSON`, `String`, `DateTime`); no SQLite-only or Postgres-only features.

## Frontend components
No frontend changes (login/signup UI belongs to a later Genie step).

## Files to change
- `backend/models.py` — add `User`, `AuthToken`.
- `backend/services.py` — add auth functions (below).
- `backend/main.py` — include the auth router and eval router; map `ServiceError` to HTTP responses.
- `backend/config.py` — add `token_ttl_days` (default none/long-lived for eval compatibility).
- `.env.example` — document any new setting.

## Files to create
- `backend/schemas.py` — Pydantic request/response models (`SignupIn`, `LoginIn`, `ProfileIn`, `EvalTokenIn`, `UserOut`, `TokenOut`) with `Literal` diet type.
- `backend/routers/__init__.py`, `backend/routers/auth.py` — `/api/auth/*` and `/api/eval/token` routes (thin; call `services`).
- `backend/deps.py` — `get_current_user` Bearer dependency.
- `backend/tests/test_auth.py` — pytest coverage for the checklist below.

## New dependencies
No new dependencies (`passlib[bcrypt]`, `bcrypt<5`, `pytest`, `httpx` already in `requirements.txt`). Tokens are opaque `secrets.token_urlsafe(32)`, so `pyjwt` is not required for this step.

## Guardrails & Rules for implementation
- All business logic lives in `backend/services.py` (`create_user`, `authenticate`, `issue_token`, `resolve_user_from_token`, `update_profile`, `create_eval_user`); routers and the future `mcp_server.py` stay thin wrappers.
- Never accept `user_id` as an MCP tool argument — always resolve it from the Bearer token via `resolve_user_from_token`. REST handlers likewise take the user from the token, never from the body.
- Structured error codes: keep the existing enum untouched and add auth-only codes `INVALID_TOKEN` (401), `INVALID_CREDENTIALS` (401), `EMAIL_TAKEN` (409), `VALIDATION_ERROR` (422). Error body shape: `{"error": {"code": "...", "message": "..."}}`.
- Validate `diet` strictly against the four allowed values; normalize allergens to lowercase/stripped, deduplicated; reject `budget <= 0`. Unknown `city` for eval token falls back to a default city centroid rather than failing (document the six supported cities: Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune).
- Eval token endpoint creates a NEW user on every call (no reuse, no shared state between evals) and the returned token must work as `Authorization: Bearer <token>` for REST now and `/mcp` later.
- Store passwords only as bcrypt hashes; store only SHA-256 of tokens; never log tokens or passwords.
- Keep models compatible with both SQLite and Supabase PostgreSQL (`postgresql://`).
- Use `logging`, never `print()`, in code reachable from MCP paths (including `resolve_user_from_token`).
- No cart/order logic in this step.

## Definition of done
- [ ] `python -c "from backend.main import app"` imports cleanly; `uvicorn backend.main:app` starts and `GET /api/health` returns 200.
- [ ] `POST /api/eval/token` with `{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}` returns 200 and `{"token": "<non-empty>"}`.
- [ ] Two identical eval-token calls return different tokens and create two distinct users.
- [ ] That token on `GET /api/auth/me` returns diet `veg`, allergens `["peanut"]`, city `Bengaluru`, budget `500`.
- [ ] `POST /api/eval/token` with `diet: "vegan"` (invalid) returns 422 with code `VALIDATION_ERROR`.
- [ ] Signup → login → `/api/auth/me` round trip works; duplicate email returns 409 `EMAIL_TAKEN`; wrong password returns 401 `INVALID_CREDENTIALS`.
- [ ] `GET /api/auth/me` with no or garbage token returns 401 `INVALID_TOKEN`.
- [ ] `PUT /api/auth/profile` updates diet/allergens/budget/address and `/me` reflects it; a `user_id` field in the body is ignored.
- [ ] DB inspection shows `password_hash` is a bcrypt hash and `auth_tokens.token_hash` is not the raw token.
- [ ] `services.resolve_user_from_token` is importable and returns the user (or raises `INVALID_TOKEN`) without any FastAPI imports.
- [ ] `pytest backend/tests/test_auth.py` passes.

