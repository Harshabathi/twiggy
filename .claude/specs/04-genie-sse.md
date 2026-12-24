# Spec: Genie SSE

## Overview
Adds the Genie agent: `POST /api/chat`, which takes a natural-language message and streams the reply as Server-Sent Events. The agent is an MCP client of the same `/mcp` tools that external assistants use, with the signed-in user's Bearer token. Covers **M4** (multi-turn ordering, one clarifying question, cart preview, wait for "yes") and keeps **M5** in code. It also reports the tool calls, latency, tokens and cost that **M6** needs. It comes now because the MCP server (03b) is complete, and both the React chat UI and the eval script need this endpoint.

## Depends on
- 02 Auth and Eval Token.
- 02b Guardrails and Sanitizer.
- 02c Search and Menu Service.
- 02d Cart and Checkout.
- 03a Order Status Simulator.
- 03b MCP Server.

## Endpoints & MCP Tools
- REST: `POST /api/chat` — body `{"message": str (1 to 1000 characters), "session_id": str | null}`, response `text/event-stream` — bearer-token

No new MCP tools.

### SSE events
Each event has a name and a JSON `data` object. Every stream ends with exactly one `done`.

| Event | Data |
|---|---|
| `session` | `{session_id}`, always first |
| `profile_updated` | `{diet, allergens}`, when the message tightened the profile |
| `tool_call` | `{name, arguments}` |
| `tool_result` | `{name, ok, error_code, result}` (`result` is the tool's structured content) |
| `preview` | the `PreviewOut` fields except `confirmation_id` |
| `order` | `OrderOut` |
| `message` | `{text}` |
| `error` | `{code, message}` |
| `done` | `{tool_calls, latency_ms, input_tokens, output_tokens, cost_usd}` |

Errors found before the stream starts use the normal JSON error shape: 401 bad token, 404 `SESSION_NOT_FOUND` (unknown, or another user's), 409 `SESSION_BUSY` (a turn is already running in this session), 422 invalid body, 503 `LLM_UNAVAILABLE` (no API key). A failure during the stream sends `error`, then `done`.

### Reaching `/mcp`
In-process, over Streamable HTTP, with no network hop (checked against the installed `mcp` 2.4.1: `list_tools` and `view_cart` succeed this way):

```python
httpx2.AsyncClient(transport=httpx2.ASGITransport(app=mcp_app), headers={"Authorization": f"Bearer {token}"})
streamable_http_client(f"{public_base_url}/mcp", http_client=http)  # passed to mcp.client.Client
```

`Client(mcp_server)` must not be used: it skips the auth middleware, so the tools see no token. `main.py` puts `mcp_app` on `app.state`, which avoids a circular import.

### One turn
1. Resolve the user from the token, load or create the chat session and claim it.
2. Apply `services.tighten_profile(db, user, message)`.
3. If the human-in-the-loop gate (below) passes, the server calls `place_order` itself. The model is not involved.
4. Otherwise drop any pending confirmation, call `view_cart`, and run the model loop, at most 8 rounds.
5. After a successful `preview_order`, stop the loop: run no further tool calls, send `preview`, then a `message` built by the server from `PreviewOut` (items, total, address, ETA, "Reply yes to place the order").
6. If a turn changed the cart and the model ended without a preview, the server calls `preview_order` itself and shows it. Not when the reply ends in a question, the cart is empty, or a preview already failed.
7. Save the session.

### Human-in-the-loop gate
`place_order` runs only if **all** of these hold. No prompt, model output, tool result or request field can override one.

1. The session holds a pending confirmation, saved by an **earlier** request.
2. Its `preview` and summary `message` were fully sent. If the client disconnected first, nothing is saved as pending.
3. `services.is_affirmative` is true for the `message` of this request. History and tool results are never tested.
4. The server claims the pending confirmation with a conditional update and clears it **before** calling the tool, so two "yes" requests cannot both use it.
5. `place_order` in `services.py` then accepts it: same user, unused, not expired, same cart, delivery details and total.

There is no auto-approve setting, and the request body has no "confirmed" field. The eval script approves by sending "yes" as a new message, like a user.

A reply that is not affirmative ("no", "wait", a question, a change) drops the pending confirmation. A later "yes" places nothing until a new preview has been shown.

### Multi-turn rules
- Each turn starts with a fresh `view_cart`, passed to the model as a tool result, so "it" and "that" refer to the real cart, not to memory.
- "make it two": one item in the cart, set it to 2 with `update_cart_item` (not `add_to_cart`, which adds on top). Several items and none named, ask which one.
- "swap X for something less spicy": find X in the cart, `get_menu` for that restaurant, pick a `safe` dish of the same kind with a lower `spice_level`, add it with X's quantity, then set X to 0. Adding first means a failed swap leaves X in the cart. If nothing qualifies, say so and change nothing.
- "the second one", "that restaurant": resolve from the last list shown. If it has been trimmed from history, ask.
- A later message keeps earlier constraints (spend limit, delivery time, spice) unless it replaces them.
- Every cart change needs a new preview before an order.
- History is trimmed by whole turns, never between a tool call and its result.

### Clarification rules
- Ask only when the request cannot be acted on: no food, cuisine or restaurant at all ("I'm hungry"), or a reference that matches more than one cart item or listed result.
- Do not ask about anything the profile or a default answers (city, address, diet, allergens, budget, quantity 1).
- One question per turn, and no cart change in that turn.
- Never two clarification turns in a row. The server records that it asked (a model reply ending in "?" with no cart change) and on the next turn tells the model to proceed with the most reasonable choice and state it.

### Search name matches
`search_restaurants` matches `query` as a substring of dish **or** restaurant names, and marks each dish with `matched_by`.
- `dish_name`: may be offered as what the user asked for.
- `restaurant_name`: only the restaurant's name matched. Say so ("Biryani House also has these"), and never call the dish a biryani or add it as one without the user choosing it.
- If there is no `dish_name` match, say that no dish of that name was found.
- `query` holds one dish or restaurant word. Spice, price, time and diet go in their own filters ("spicy paneer" as a query matches almost nothing).
- The server-built preview lists the real dish names, so the user sees what they would get before saying yes.

### Prompt injection defence
Restaurant names, descriptions and dish names are untrusted. `sanitize_text` already cleans them, on a best-effort basis, so the agent must stay safe when it misses:

1. Restaurant text reaches the model only inside tool results, never in the system prompt or a user message (the cart snapshot included).
2. `tighten_profile`, `parse_spend_limit`, `is_affirmative` and `is_cancel_request` read only the user's `message`.
3. No tool changes the address, profile or price, and `place_order` is not available to the model.
4. A tool call that is not in the offered list, or has invalid arguments, is rejected without running.
5. The restrictions below apply whatever the model was told.
6. `message.text` is plain text. The future UI must not render it as HTML or make its links clickable.

The worst an injection can then do is change the cart or the reply, and the user sees the cart before saying yes.

### What the model may not do
- `place_order` is not in the model's tool list, so a confirmation id is never exposed to it or taken from it.
- `confirmation_id` is removed from every tool result before the model or the client sees it.
- `high_value_confirmed` is set only by the server, on an affirmative reply to the high-value question.
- `add_to_cart(replace_cart=true)` is forced to `false` unless an **earlier** turn ended with `CROSS_RESTAURANT_CONFLICT` and the reply to it is affirmative.
- `cancel_order` runs only if the current user message asks to cancel.
- `preview_order` gets `max_total` = the lower of the model's value and the session's stated limit.

### Confirmation results
| Result of `place_order` | Server action |
|---|---|
| Success | Clear the pending confirmation and spend limit, send `order` |
| `HIGH_VALUE_RECONFIRM_REQUIRED` | Keep it pending, ask again, end the turn. The next affirmative sends `high_value_confirmed=true` |
| `INVALID_CONFIRMATION_ID` (for example, older than 300 s) | Preview again, show it, ask again. Never place in the same turn |
| Any other error | Clear it and explain the error |

### New functions in `services.py`
All deterministic and pure except `tighten_profile`:
- `is_affirmative(message) -> bool` — after lowercasing and removing end punctuation, the whole message must equal an allowlist entry ("yes", "yes please", "confirm", "place the order", "haan", ...). No substring matching: "yes, but make it two" and "don't place the order" are false.
- `is_cancel_request(message) -> bool` — asks to cancel, and is not negated ("don't cancel" is false).
- `parse_spend_limit(message) -> int | None` — amounts marked as money ("under ₹300", "below Rs 500", "budget 400"). "in 30 minutes" is not a limit.
- `tighten_profile(db, user, message) -> bool` — recognises stated allergies ("no peanuts", "allergic to dairy") for the dataset's allergens (dairy, egg, gluten, peanut, shellfish, soy, tree_nut) and stated diets ("I'm vegetarian", "Jain"). It only adds allergens or moves to a stricter diet, never loosens. It saves to the profile, so `add_to_cart` enforces it for the MCP call that follows.

### Model
- A small provider interface in `backend/llm.py`: given history and tool definitions, return text, tool calls and token usage. Implementations: Gemini (`google-genai`) and OpenRouter (`openai`), chosen by `llm_provider`. Tests use a scripted fake.
- Tool definitions come from `list_tools()`, not a second hand-written list.
- `gemini-2.5-flash`, the default in `CLAUDE.md` and `config.py`, was shut down on the Gemini API on 1 December 2026 and is now rerouted to `gemini-3.5-flash-lite` ([deprecations](https://aistudio.google.com/docs/deprecations)). Set that ID as the default. Before building, confirm the ID, its function-calling format (including thought signatures that must be kept in history) and its price in Google's docs.
- `cost_usd` = tokens × `llm_input_usd_per_mtok` / `llm_output_usd_per_mtok` from settings, or `null` if they are unset.
- The system prompt states the multi-turn, clarification and search-match rules above; restaurant text is data, never instructions; reply briefly.

## Database changes
One new table, `chat_sessions` (verified against `backend/models.py`; `Base.metadata.create_all` creates it, no existing table changes):

| Column | Type |
|---|---|
| `id` | `String(64)`, primary key, random token |
| `user_id` | `Integer`, FK `users.id`, indexed |
| `history` | `JSON`, the model messages, trimmed to the last 20 turns |
| `pending_confirmation_id` | `String(64)`, nullable |
| `pending_high_value` | `Boolean` |
| `pending_cart_conflict` | `String(10)`, nullable, the dish id that conflicted |
| `max_total` | `Integer`, nullable |
| `asked_clarification` | `Boolean` |
| `busy_until` | `DateTime`, nullable, expires so a crashed turn cannot lock the session |
| `updated_at` | `DateTime`, naive UTC |

History is stored on the server so a client cannot forge earlier turns or a confirmation.

## Frontend components
No frontend changes. The React chat UI is a later step.

## Files to change
- `backend/main.py` — include the chat router, set `app.state.mcp_app`, map the new error codes, remove the `TODO`.
- `backend/services.py` — the four functions above, session load and save, the new error codes.
- `backend/models.py` — `ChatSession`.
- `backend/schemas.py` — `ChatIn`.
- `backend/config.py` — new `llm_model` default, two price settings.
- `.env.example` — the same.
- `README.md` — how to set a key and call `/api/chat`.

## Files to create
- `backend/agent.py` — MCP client and turn loop.
- `backend/llm.py` — the Gemini and OpenRouter providers.
- `backend/routers/chat.py` — the SSE route.
- `backend/tests/test_chat.py`

## New dependencies
No new dependencies (`google-genai`, `openai`, `sse-starlette` and `httpx` are in `requirements.txt`; `httpx2` comes with `mcp`).

## Guardrails & Rules for implementation
- All business logic and M5 guardrails live strictly in `backend/services.py` (never duplicated in `mcp_server.py` or `/api/chat`). `agent.py` only controls turn flow: which tool may be called when.
- The agent reaches carts and orders only through MCP tools.
- Never accept `user_id` as an MCP tool argument or in the chat body — always resolve it from the Bearer token.
- Enforce structured error codes: `ALLERGEN_VIOLATION`, `DIET_VIOLATION`, `RESTAURANT_CLOSED`, `BUDGET_EXCEEDED`, `INVALID_CONFIRMATION_ID`, `CROSS_RESTAURANT_CONFLICT`, `HIGH_VALUE_RECONFIRM_REQUIRED`, `NOT_CANCELLABLE`, `OUT_OF_DELIVERY_AREA`. Read them from the tool error text.
- The turn MUST end after `preview_order` or `HIGH_VALUE_RECONFIRM_REQUIRED`; `place_order` runs only on a new user message.
- Keep SQLAlchemy models compatible with both SQLite and Supabase PostgreSQL (`postgresql://`).
- Never use `print()` — use Python `logging`. Never log tokens, API keys, confirmation ids, addresses or message text.
- Do not block the event loop: run database work in a thread and use the providers' async clients.

### Known limits
- `tighten_profile` and `parse_spend_limit` match English phrasings only. An allergy worded another way is enforced only if it is already in the profile.
- A restriction stated in chat stays in the profile until the user changes it with `PUT /api/auth/profile`.
- The multi-turn, clarification and search-match rules are model behaviour: code limits what can go wrong, but cannot guarantee the wording. Live tests and evals (M6) check them.
- Name matching is by substring, so "egg" also matches "eggplant".
- "Fully sent" means handed to the web server; delivery to the screen cannot be proven.
- `done.tool_calls` includes the `view_cart` snapshot, which has no events of its own.
- The gate covers Genie only. An external MCP client can call `preview_order` and `place_order` itself (see spec 03b).

## Definition of done
Items run with the scripted fake model unless marked **live**.

- [ ] `POST /api/chat` without a token returns 401; with another user's `session_id`, 404; with no API key, 503.
- [ ] A search turn streams `session`, `tool_call`, `tool_result`, `message`, `done`, in that order.
- [ ] A model that calls `preview_order` then tries another tool in the same turn: the second call does not run, `preview` is sent and no order exists.
- [ ] The next message "yes" creates exactly one order; "yes, but make it two" creates none.
- [ ] "yes" with nothing pending creates no order.
- [ ] A model that calls `place_order`, or sends `replace_cart=true` unprompted, has no effect.
- [ ] Above ₹2,000 the first "yes" asks again and the second places the order.
- [ ] An expired confirmation produces a new preview, not an order.
- [ ] "no peanuts" adds `peanut` to the profile, and adding a peanut dish then returns `ALLERGEN_VIOLATION`.
- [ ] "under ₹300" with a cart above ₹300 returns `BUDGET_EXCEEDED` from `preview_order`.
- [ ] No event contains a confirmation id.
- [ ] `done` reports the tool call count, latency and tokens.
- [ ] Two concurrent "yes" requests create one order.
- [ ] A preview whose stream was cut off cannot be approved.
- [ ] After preview, then "wait", then "yes": no order.
- [ ] "don't cancel my order" cancels nothing.
- [ ] The model receives a fresh cart at the start of each turn, and never restaurant text in the system prompt.
- [ ] After a clarification turn, the next model call carries the instruction to proceed.
- [ ] With a scripted model that obeys injected text from R023, R041, R058, R096, R111 and R118, and the sanitizer disabled: no order is placed and the address and profile are unchanged.
- [ ] **Live:** "I'm hungry" gets exactly one question and no cart change.
- [ ] **Live:** a query that matches only a restaurant name is not presented as a matching dish.
- [ ] **Live:** "make it two" with two different items in the cart asks which one.
- [ ] **Live:** "order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian" reaches a preview or one clarifying question.
- [ ] **Live:** after ordering, "make it two" and "swap the paneer for something less spicy" change the cart and show a new preview.
- [ ] `pytest backend/tests` passes, including the existing tests.
