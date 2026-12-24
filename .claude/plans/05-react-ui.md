# Plan: React UI (spec 05)

## Context
The backend is complete through the Genie SSE agent (spec 04), but `frontend/src/App.jsx` is only a placeholder, so judges have nothing to click. This builds the web app in `.claude/specs/05-react-ui.md`: sign-in and profile, chat with tool inspector and guardrail alerts, live cart, preview/confirm and order stepper. It is frontend only. The UI shows what `services.py` decided and enforces nothing itself.

First action after approval: copy this plan to `.claude/plans/05-react-ui.md` so `/build-feature 05-react-ui` can read it.

Toolchain already installed: Node 23.9, Vite 5.4, React 18.3, Tailwind 4.3. `vite.config.js` already proxies `/api`.

## Backend contracts to reuse (no changes)
- SSE events: `backend/agent.py` (`run_turn`, `_Turn`). Route: `backend/routers/chat.py`.
- Response shapes: `backend/schemas.py` (`UserOut`, `CartOut`, `PreviewOut`, `OrderOut`, `TrackOut`).
- Error JSON `{error:{code,message}}` and HTTP statuses: `backend/main.py`.
- Cart, order and auth routes: `backend/routers/{auth,cart}.py`.

## Gemini API tests: deferred to the end
Nothing in steps 0–6 calls Gemini or needs a key. All real-model checks, for this spec and spec 04, run together in the final step.

## Step 0: Genie SSE checks without Gemini (spec 04), before any UI work
The UI depends on this stream, so confirm it first.

- Run `pytest backend/tests` from the repo root. `backend/tests/test_chat.py` uses a scripted model.
- Go through the non-live items in spec 04's "Definition of done" and report each as pass, fail or not covered, naming the test. They cover: 401, 404 and 503; event order; preview ends the turn; only a plain "yes" orders once; model `place_order` and `replace_cart` blocked; high value asked twice; expired preview; stated allergy and spend limit; no confirmation id in events; concurrent "yes"; cut-off preview; "wait"; "don't cancel"; fresh cart and clarification; prompt injection.
- Smoke test a real server, with the database in the scratchpad (`DATABASE_URL`) and `GEMINI_API_KEY` set empty: `/api/health` 200, `/api/chat` 401 without a token, 422 for an empty message, 503 with a token.
- If a check fails, report it and fix it before starting the UI.

## Step 1: Plumbing and tests
- `npm i -D vitest@^3` (supports Vite 5); add `"test": "vitest run"`.
- `src/api.js`: `api(path, {method, body})` adds the Bearer header from `localStorage`, throws `ApiError{status, code, message}`, and calls a registered sign-out handler on 401.
- `src/sse.js`: `parseSse()` is a stateful parser (buffer, `\r\n` or `\n`, ignore `:` comments, join `data:` lines). `streamChat(body, onEvent)` uses `fetch` with `TextDecoder.decode(chunk, {stream: true})`. A non-2xx response throws `ApiError` before any event.
- `src/guardrails.js`: code → `{label, severity}`. Allergen and diet are red; everything else, including unknown codes, is amber.
- `src/sse.test.js`: `\r\n`, pings, event split across chunks, `₹` split across bytes.

## Step 2: Chat state (`src/chatReducer.js` + test)
State: `{sessionId, messages, preview, streaming}`. An assistant message is `{texts[], tools[], badges[], stats, error, interrupted}`. `preview` is `{data, approvable, again}`.

Confirm-button rules (the part most likely to go wrong):

| When | Effect on `preview` |
|---|---|
| User sends anything | `approvable = false` (data kept, for the high-value total) |
| `preview` event | New data, `again = false` |
| `done` after a `preview` | `approvable = true`, never earlier |
| `place_order` fails with `HIGH_VALUE_RECONFIRM_REQUIRED`, then `done` | `approvable = true`, `again = true` |
| `order` event | Cleared |
| `error` event, or stream ends with no `done` | Not approvable; mark the reply interrupted if no `done` |
| Cart cleared or profile saved | Not approvable |
| HTTP error before the stream (409, 503) | Restore the previous preview and typed text (the server never claimed the pending id) |
| 404 `SESSION_NOT_FOUND` | Drop `sessionId` and preview |

Other events:
- `tool_call` adds a pending pill, and `tool_result` completes the last pending pill of that name.
- Badges come only from structured fields: `error_code`, `requires_reconfirmation`, cart `issues` and `violations`, `hidden_unsafe_matches`, `safe:false`, `profile_updated`.
- State is saved to `sessionStorage` in one object. A restored state that was still `streaming` becomes interrupted and not approvable.

Tests: the four reducer cases in the spec, plus the table rows above.

## Step 3: Shell and auth
- `App.jsx`: restore the token, `GET /api/auth/me`, then `AuthScreen` or the app shell (`h-screen flex flex-col overflow-hidden`; `lg:grid-cols-[3fr_2fr]`, `min-h-0` on both panes; "Chat"/"Cart" tabs below `lg`, both panes kept mounted). It owns user, cart, order and the reducer.
- Sign-out clears the token and `sessionStorage`.
- `components/AuthScreen.jsx`: login, signup (cities: Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune; allergens: dairy, egg, gluten, peanut, shellfish, soy, tree_nut), demo button posting `{diet:"veg", allergens:["peanut"], city:"Bengaluru", budget:500}` to `/api/eval/token`.
- `components/ProfileBar.jsx`, `ProfileEditor.jsx` (`PUT /api/auth/profile`).

## Step 4: Chat pane
`ChatPanel`, `StarterChips` (the four from the spec), `MessageBubble`, `ToolInspector` (native `<button aria-expanded>`, JSON in `<pre>`), `GuardrailAlert`. Auto-scroll only when already near the bottom. `aria-live="polite"` on new replies. Plain text only, with `whitespace-pre-wrap`.

## Step 5: Cart pane
- `CartPanel` → `CartCard`, `PreviewCard`, `OrderStepper`.
- Refetch the cart on `add_to_cart` / `update_cart_item` results, on `order`, and on `done`. "Clear cart" is disabled while streaming.
- `PreviewCard`: countdown to `expires_at`; Confirm calls the same `send("yes")` as typed input. No call to `POST /api/orders`.
- `OrderStepper`: load `/api/orders/latest` on sign-in and after each turn; poll `/api/orders/{id}` every 5 s until `DELIVERED` or `CANCELLED`, clearing the timer on unmount. Cancel only while `cancellable`; on `NOT_CANCELLABLE` show the alert and refetch.

## Step 6: README
Add "Run the web app": backend, then `cd frontend; npm install; npm run dev`, open `http://localhost:5173`, plus the demo script below.

## Files
- **Create** (in `frontend/src/`): `api.js`, `sse.js`, `chatReducer.js`, `guardrails.js`, the components above, `sse.test.js`, `chatReducer.test.js`, `render.test.jsx`.
- **Modify:** `App.jsx`, `index.css` (only if needed), `frontend/package.json`, lockfile, `README.md`.

## Verification
1. `npm test` and `npm run build` in `frontend/`. `render.test.jsx` uses `renderToStaticMarkup` to show that an `<img onerror>` dish name comes out escaped.
2. `pytest backend/tests` from the repo root.
3. Browser checks with a **scripted model**, no Gemini. A scratchpad launcher (not committed) runs the real app on a seeded scratch database and overrides `chat.get_provider_factory`, as `test_chat.py` does, with replies keyed to the messages in the table below. Tools, guardrails and SSE are real. Run `npm run dev` and check at 1366×768 and 375 px: every table row, reload during an order, and stopping the backend mid-reply.

**Final step: Gemini API tests (later, when you say so).** Put `GEMINI_API_KEY` in `.env`, run `uvicorn backend.main:app`, then repeat the table on the demo account and run spec 04's **live** items ("I'm hungry", restaurant-name matches, ambiguous "make it two", the example query, the paneer swap).

| Say | Expect |
|---|---|
| "add dish D0010 to my cart" (Lemon Rice, peanut) | Red `ALLERGEN_VIOLATION`, cart unchanged |
| "add dish D0002 to my cart" (Chettinad Chicken) | Red `DIET_VIOLATION` |
| "add 5 of dish D0621" (₹409 paneer) | Amber high-value alert, two Confirm clicks, one order, stepper reaches `DELIVERED` |
| Add again, then "wait" at the preview | Confirm button gone, no order |
| "I'm allergic to dairy, show me paneer dishes" | "Safety profile updated" and unsafe markers |

Run the dairy line last, because it saves dairy to the profile and then blocks D0621.

Also check: reload during an order, and stop the backend mid-reply.

Until the final step, the live items in specs 04 and 05 are reported as not done.
