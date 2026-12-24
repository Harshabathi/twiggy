# Plan: Genie SSE (spec 04)

## Context
The nine MCP tools work, but nothing turns a sentence into tool calls, so M4 is missing and the eval script (M6) and React chat UI have no endpoint. This adds `POST /api/chat` (SSE) as specified in `.claude/specs/04-genie-sse.md`: an MCP client of `/mcp`, with the human-in-the-loop gate, multi-turn and clarification rules, search name-match awareness and injection defences.

Live verification uses a **Gemini API key** (your choice). OpenRouter is added as a second provider and unit-tested only.

First action after approval: copy this plan to `.claude/plans/04-genie-sse.md` so `/build-feature` can read it.

## Step 0: Gemini spike (scratchpad script, needs your key)
You put `GEMINI_API_KEY=...` in `.env` (gitignored; check `.gitignore` covers it). Current Google docs describe the newer Interactions API, so these `generate_content` points are unverified:

1. `gemini-3.5-flash-lite` accepts a tool declared with `parameters_json_schema` = the MCP `inputSchema`, with automatic function calling disabled.
2. A replayed model turn keeps `thought_signature` after base64 round-trip through JSON.
3. A server-made `view_cart` call/result pair (no signature) is accepted. If it is rejected, try Google's placeholder signature; if that fails, pass the cart as a labelled JSON block in a separate user-role part (never the system prompt) and update the spec's injection rule 1.

If no key is available, build against the fake model and leave 1–3 and the live checks open.

## Step 1: Guardrail functions (`backend/services.py`)
Pure, message-only, each with table tests:

| Function | Rule |
|---|---|
| `is_affirmative` | NFKC, lowercase, collapse spaces, strip end punctuation, then exact match in a `frozenset` |
| `is_cancel_request` | contains "cancel" and no negation ("don't", "do not", "not", "never") |
| `parse_spend_limit` | needs ₹ / Rs / rupees / INR, or "budget N"; never a bare number before "min" |
| `tighten_profile` | first-person diet statements and negated allergen phrases only; reuses `_normalize_allergens`, `DIETS`, `update_profile`; order nonveg < eggetarian < veg < jain |

`tighten_profile` must ignore "I'm not vegetarian", "veg biryani" and "something with egg".

## Step 2: Session storage
- `backend/models.py`: `ChatSession`, columns as in the spec's table.
- `backend/services.py`: `open_chat_session(db, user, session_id)` (404 for unknown or foreign), claim with a conditional `UPDATE ... WHERE busy_until IS NULL OR busy_until < now` (same pattern as the confirmation claim in `place_order`), `claim_pending_confirmation`, `save_chat_session` (trims to 20 whole turns, releases the claim).
- New codes `SESSION_NOT_FOUND`, `SESSION_BUSY`, `LLM_UNAVAILABLE`, mapped in `main._STATUS` to 404, 409, 503.

## Step 3: `backend/llm.py` (providers, split from the turn loop)
- Neutral history entry: `{role: user|assistant|tool, text, tool_calls: [{id, name, args, signature}], name, result}`.
- `Provider.complete(system, history, tools) -> Reply(text, tool_calls, input_tokens, output_tokens)`.
- `GeminiProvider`: `client.aio.models.generate_content`; output tokens include `thoughts_token_count`.
- `OpenRouterProvider`: `AsyncOpenAI(base_url="https://openrouter.ai/api/v1")`.
- `get_provider()`: raises `LLM_UNAVAILABLE` when the key is empty.
- SDK errors become one `error` event with a fixed message; keys and message text are never logged.

## Step 4: `backend/agent.py` (turn loop)
`run_turn(session_factory, mcp_app, provider, token, session_id, message)` is an async generator of `(event, data)`.

- **MCP helper:** `list_tools()` and `call_tool()` each open their own `httpx2.ASGITransport` + `Client` (pattern in the spec, already tested). No client context spans a `yield`, which avoids anyio cancel-scope errors when a stream is closed. It parses the `CODE:` from error text and removes `confirmation_id` from results, keeping it aside for the server.
- **Tool policy** (one function, applied to every model call): reject unlisted names; hide `place_order`; force `replace_cart=false` except for the recorded conflict dish after an affirmative reply; block `cancel_order` without `is_cancel_request`; set `preview_order.max_total` to the lower of the model's and the session's.
- **Flow:** tighten profile → gate → else clear pending, `view_cart`, model loop (max 8 rounds).
- **Preview:** stop the loop at once, yield `preview` and a server-built `message`, and only **then** record the pending id, save, and yield `done`.
- **`finally`:** release the session claim without setting a pending id (synchronous call, so cancellation cannot skip it).
- **Confirmation results:** as the spec's table (success, high value, expired → new preview, other error).
- **Clarification:** set the flag when the reply ends in "?" and nothing changed the cart; next turn append "proceed, do not ask again" to the system prompt.
- **System prompt:** a constant with the spec's multi-turn, clarification and name-match rules. No restaurant or user data is formatted into it.
- Database work runs through `anyio.to_thread.run_sync`.

## Step 5: Route and wiring
- `backend/routers/chat.py`: `POST /api/chat` returns `EventSourceResponse` (sse-starlette). Token check, provider and session claim happen **before** streaming, so they return JSON errors.
- Dependencies `get_session_factory`, `get_mcp_app`, `get_provider`, so tests can override them.
- `backend/deps.py`: `get_bearer_token` reusing `_bearer`, since the agent needs the raw token.
- `backend/main.py`: include the router, set `app.state.mcp_app`, remove the TODO.
- `backend/schemas.py`: `ChatIn` (message 1–1000 characters).
- `backend/config.py`, `.env.example`: `llm_model="gemini-3.5-flash-lite"`, `llm_input_usd_per_mtok`, `llm_output_usd_per_mtok` (default `None`; example values 0.30 and 2.50, from third-party listings, so check Google's pricing page). `llm.py` reads keys through `settings`.
- `README.md`: set the key, get a token, call `/api/chat` with `curl -N`.

## Step 6: `backend/tests/test_chat.py`
- Reuse `sessions`, `INJECTED`, `INJECTION_MARKERS` (`test_search.py`) and `order_count`, `CLOSED_DISH`, `OTHER_DISH` (`test_cart.py`).
- `FakeProvider` replays a script and records the history and system prompt it received.
- Turn tests call `run_turn` directly under `@pytest.mark.anyio`, inside `server.session_manager.run()` on a fresh `create_mcp_server(sessions)`. HTTP status codes and event order use `TestClient` with the dependency overrides.
- One test per non-live item in the spec's Definition of done. Cut-off preview: `aclose()` the generator after `preview`, then send "yes". Expiry: move `expires_at` into the past. Injection: monkeypatch `sanitize_text` to identity.

## Spec adjustments (made with the code)
- Provider code moves to `backend/llm.py`.
- "Fully sent" means handed to the web server; delivery to the screen cannot be proven. Add to Known limits.
- Anything step 0 changes.

## Verification
1. `pytest backend/tests` (new and existing).
2. Live: run `uvicorn` against a temporary database in the scratchpad (seeded with `python -m backend.seed`), get an eval token, and drive the five **live** items with a script that reads the SSE stream. Report the real tool calls, latency, tokens and any rule the model ignored. Stop only that server.
3. Check `twiggy.db` still starts: `create_all` adds `chat_sessions` without touching other tables.

## Out of scope
React chat UI, eval script, OAuth, token streaming of the reply (each `message` is sent whole).
