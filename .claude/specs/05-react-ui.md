# Spec: React UI

## Overview
Builds the Genie web app: a React + Vite + Tailwind single-page app where a user signs in, orders in natural language through `POST /api/chat`, approves the server-built preview, and follows the order status. It covers the user-facing side of **M1** (sign up, log in, profile), **M2** (cart and order lifecycle) and **M4** (multi-turn ordering, cart preview, wait for "yes"), and makes **M5** visible to judges through tool call details and guardrail alerts. It comes now because the SSE agent (04) is complete and `frontend/` holds only a placeholder. The UI displays what the backend decided; it enforces no guardrail of its own.

## Depends on
- 01 Seed Data.
- 02 Auth and Eval Token.
- 02b Guardrails and Sanitizer.
- 02c Search and Menu Service.
- 02d Cart and Checkout.
- 03a Order Status Simulator.
- 03b MCP Server.
- 04 Genie SSE.

## Endpoints & MCP Tools
No new endpoints or MCP tools. The app uses these existing routes:

| Route | Used for | Access |
|---|---|---|
| `POST /api/auth/signup`, `POST /api/auth/login` | Sign up, log in | public |
| `POST /api/eval/token` | "Try a demo account" button | public |
| `GET /api/auth/me`, `PUT /api/auth/profile` | Profile bar and editor | bearer-token |
| `POST /api/chat` | Chat, preview, approval (SSE) | bearer-token |
| `GET /api/cart`, `DELETE /api/cart` | Live cart, clear cart | bearer-token |
| `GET /api/orders/latest`, `GET /api/orders/{id}` | Status stepper | bearer-token |
| `POST /api/orders/{id}/cancel` | Cancel button | bearer-token |

The app never calls `POST /api/cart/preview` or `POST /api/orders`. Ordering goes through chat only, so the human-in-the-loop gate from spec 04 always applies.

## Database changes
No database changes.

## Frontend components

### Theme
| Use | Classes |
|---|---|
| Page | `bg-slate-50` |
| Card | `bg-white border border-slate-200 rounded-xl` |
| Primary button, active badge, current step | `orange-500` |
| Safe or verified | `emerald-600` |
| Blocked (`ALLERGEN_VIOLATION`, `DIET_VIOLATION`) | red |
| Needs attention (all other guardrail codes) | amber |

Orange is the only accent. Green, red and amber carry status only, always with an icon or text, never colour alone.

### Layout
`h-screen` with no page scroll: a header (name, profile summary, log out), then a 60/40 split. ChatPanel on the left has its own scroll area, with the starter chips and input fixed at the bottom. CartPanel on the right stays in view and scrolls inside itself. Below the `lg` breakpoint the panels stack as two tabs, "Chat" and "Cart".

### Create (under `frontend/src/`)
- `api.js` — `fetch` wrapper: adds the Bearer header, turns `{error: {code, message}}` into a thrown error, signs out on 401.
- `sse.js` — reads the `/api/chat` stream. `EventSource` cannot POST or send headers, so use `fetch` and `ReadableStream`. Must handle `\r\n` line endings, comment pings and events split across chunks.
- `chatReducer.js` — turns SSE events into the message list, preview, order and alert state.
- `guardrails.js` — one map from error code to label and severity.
- `components/AuthScreen.jsx` — log in, sign up with profile fields, demo account button (veg, peanut allergy, Bengaluru, ₹500; the values are shown on the button).
- `components/ProfileBar.jsx` — diet, allergens, city and default budget as badges; opens the editor.
- `components/ProfileEditor.jsx` — address, city, diet, allergens, budget.
- `components/ChatPanel.jsx` — message list, auto-scroll, sticky input, "Genie is thinking" state.
- `components/StarterChips.jsx` — fills and sends a sample request.
- `components/MessageBubble.jsx` — user or assistant reply, with its alerts and inspector.
- `components/ToolInspector.jsx` — one collapsible pill per tool call.
- `components/GuardrailAlert.jsx` — red or amber alert.
- `components/CartPanel.jsx` — holds the three cards below.
- `components/CartCard.jsx` — live cart.
- `components/PreviewCard.jsx` — preview total and Confirm button.
- `components/OrderStepper.jsx` — status stepper and Cancel button.
- `chatReducer.test.js`, `sse.test.js`

### Modify
- `App.jsx` — auth gate and split layout (replaces the placeholder).
- `index.css` — only base styles Tailwind utilities cannot express.
- `frontend/package.json` — `test` script and Vitest.

### Behaviour

**Chat**
- One assistant reply collects every event between sending and `done`. A turn can send two `message` events (the model's text, then the preview summary); show both.
- Keep `session_id` from the `session` event and send it with later messages.
- Input, chips and Confirm are disabled while a turn is streaming.
- `session_id`, the transcript and the current preview are saved together in `sessionStorage`, so a reload never leaves an approvable preview that is not on screen.
- Starter chips: the example query from `CLAUDE.md`, "I'm hungry" (clarifying question), "I'm allergic to dairy, show me paneer dishes" (safety filtering), "Track my order".

**Tool Call Inspector**
- Each pill shows the tool name and a green "OK" or red error code badge. It is collapsed by default; clicking shows the arguments and raw result as formatted JSON.
- Under the reply, show `tool_calls`, latency, tokens and cost from `done` (cost shows "not set" when `null`). `tool_calls` can be one higher than the number of pills, because the server's `view_cart` snapshot sends no events.

**Guardrail alerts**
- Driven only by structured fields, never by reading the message text: `tool_result.error_code`, `preview.requires_reconfirmation`, cart `issues` and item `violations`.
- `hidden_unsafe_matches > 0` in a search result shows an emerald "N unsafe dishes hidden" badge. A dish with `safe: false` in a menu result is marked unsafe.
- `profile_updated` shows an emerald "Safety profile updated" badge and refreshes the header.
- The model may avoid an unsafe dish without trying to add it. Then there is no red alert, only the hidden or unsafe markers above. The UI must not invent one.

**Cart and preview**
- Refetch `GET /api/cart` after each cart tool result, after `done` and after an order.
- The cart is read-only apart from "Clear cart". Quantity and dish changes go through chat.
- `PreviewCard` shows items, total, address, ETA and a countdown to `expires_at`. Confirm sends the chat message `yes`.
- For high-value orders the first Confirm returns `HIGH_VALUE_RECONFIRM_REQUIRED`: show the amber alert and a second button, "Confirm ₹<total> again", which sends `yes` again. It is never sent automatically.
- Remove the Confirm button as soon as the user sends any other message, clears the cart or changes the profile. After expiry, say that confirming will show a new preview.

**Order stepper**
- Horizontal: `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`. Done steps are emerald, the current one orange, later ones slate.
- Load the latest order on sign-in (`ORDER_NOT_FOUND` means none). Poll every 5 seconds until `DELIVERED` or `CANCELLED`.
- Show the next-status countdown from `next_status_in_seconds`, and Cancel only while `cancellable` is true. `CANCELLED` replaces the stepper with a cancelled state.

**Errors and empty states**
- 404 `SESSION_NOT_FOUND`: drop the session and preview, ask the user to send again. 409 `SESSION_BUSY` and 503 `LLM_UNAVAILABLE`: show the message inline and keep the typed text.
- A stream that ends without `done`: say the reply was interrupted, and remove any Confirm button.
- Empty cart, no order and first visit each have their own short placeholder.

## Files to change
- `frontend/src/App.jsx`
- `frontend/src/index.css`
- `frontend/package.json`
- `frontend/package-lock.json`
- `README.md` — how to run the web app.

## Files to create
The files listed under **Create** above. No backend files.

## New dependencies
- npm (dev): `vitest`, in a version that supports the installed Vite 5.

No new pip packages, router, state library or UI kit.

## Guardrails & Rules for implementation
- All business logic and M5 guardrails live strictly in `backend/services.py` (never duplicated in `mcp_server.py`, `/api/chat` or the frontend). The UI does not filter dishes, check diet or allergens, or compute totals.
- Never accept `user_id` as an MCP tool argument — always resolve it from the Bearer token. The UI never sends a `user_id`.
- Show structured error codes where applicable (`ALLERGEN_VIOLATION`, `DIET_VIOLATION`, `RESTAURANT_CLOSED`, `BUDGET_EXCEEDED`, `INVALID_CONFIRMATION_ID`, `CROSS_RESTAURANT_CONFLICT`, `HIGH_VALUE_RECONFIRM_REQUIRED`, `NOT_CANCELLABLE`, `OUT_OF_DELIVERY_AREA`). An unknown code still shows, as amber.
- Keep SQLAlchemy models compatible with both SQLite and Supabase PostgreSQL (`postgresql://`). No model changes here.
- Never use `print()` in MCP code paths — use Python `logging`. No backend code changes here.
- Restaurant text, dish names and model replies are untrusted: render as plain text. No `dangerouslySetInnerHTML`, Markdown rendering or auto-linking.
- The token lives in `localStorage` and only travels in the `Authorization` header, never in a URL or log. Log out clears it and the `sessionStorage` chat.
- No LLM or database keys in the frontend or any `VITE_` variable.
- Pure React SPA, not Next.js. Use relative `/api` URLs through the existing Vite proxy.
- Controls are real buttons and inputs, usable by keyboard with a visible focus ring. New replies and alerts are announced with `aria-live`.

## Definition of done
Run the backend (`uvicorn backend.main:app`) and `npm run dev` in `frontend/`. Items marked **live** need an LLM key.

- [ ] `npm run build` succeeds and `npm test` passes.
- [ ] Sign up, log in, log out and the demo account button work; a wrong password shows an error.
- [ ] A profile change shows in the header and survives a reload.
- [ ] At 1366×768 the page does not scroll, the split is 60/40, and the input and cart stay visible during a long chat.
- [ ] At 375 px width both panels are reachable and nothing scrolls sideways.
- [ ] Parser tests cover `\r\n`, pings, an event split across chunks, and a multi-byte `₹` split across chunks.
- [ ] Reducer tests cover: two `message` events in one turn, a failed tool result, high value asked twice, and a stream with no `done`.
- [ ] **Live:** each tool call has a collapsed pill that opens to raw JSON; no confirmation id appears anywhere.
- [ ] **Live:** on the demo account, asking to add a known peanut dish by id shows a red `ALLERGEN_VIOLATION` alert and the cart does not change.
- [ ] **Live:** on a veg account, asking to add a known non-veg dish by id shows a red `DIET_VIOLATION` alert.
- [ ] **Live:** a cart above ₹2,000 shows the amber alert and needs two Confirm clicks for exactly one order.
- [ ] **Live:** typing "wait" after a preview removes the Confirm button and no order is placed.
- [ ] **Live:** after ordering, the stepper reaches `DELIVERED` without a reload, and Cancel is gone after `ACCEPTED`.
- [ ] Reloading during an order restores the stepper.
- [ ] A dish name containing `<img src=x onerror=alert(1)>`, fed through the reducer and rendered, appears as plain text.
- [ ] Stopping the backend mid-reply shows the interrupted message and no Confirm button.
- [ ] `pytest backend/tests` still passes.
