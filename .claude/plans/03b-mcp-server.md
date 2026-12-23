# Plan: MCP Server (spec 03b)

## Context
M2 is complete in `backend/services.py`, but `backend/mcp_server.py` is only a `TODO`, so no assistant can order (M3). The Genie agent (M4) and evals (M6) depend on these tools too. Spec: `.claude/specs/03b-mcp-server.md`.

Outcome: nine tools at `/mcp` (Streamable HTTP, per-user Bearer token), each a thin wrapper over one service function.

## Two changes from the spec

1. **Attach routes instead of mounting at `/`.** A test run showed that `app.mount("/", ...)` changes REST behaviour: a wrong method returns 404 instead of 405, a trailing slash stops redirecting, and unknown paths return plain text. Adding the MCP app's two paths as Starlette `Route`s keeps REST as it is, with the same auth, host check and `/mcp` path. Update the spec's "Mounting" section to match.
2. **Send timestamps with a UTC marker.** `expires_at` and `created_at` are naive (`2026-12-23T10:00:00`) while the output schema says `date-time`, which requires a timezone. Clients built on the TypeScript SDK (Inspector, Cursor) validate results against that schema and are likely to reject them.

## Steps

### 1. Config and requirements
- `backend/config.py`: `public_base_url: str = "http://localhost:8000"`
- `.env.example`: `PUBLIC_BASE_URL=http://localhost:8000`
- `requirements.txt`: `mcp[cli]>=2.4,<3`

### 2. `backend/schemas.py`
Add `UtcDatetime = Annotated[datetime, AfterValidator(...)]` that sets `tzinfo=timezone.utc` on naive values. Use it for `PreviewOut.expires_at`, `OrderOut.created_at` (inherited by `TrackOut`). The database stays naive UTC; REST responses gain the `Z` too.

### 3. `backend/mcp_server.py`

| Piece | Content |
|---|---|
| `_TokenVerifier(session_factory)` | `verify_token` runs `services.resolve_user_from_token` via `anyio.to_thread.run_sync`; returns `AccessToken(token=..., client_id=str(user.id), scopes=[])`, or `None` on `ServiceError` |
| `create_mcp_server(session_factory)` | `MCPServer("Twiggy", instructions=..., token_verifier=..., auth=AuthSettings(...))`, registers the tools |
| `create_mcp_app(server)` | `server.streamable_http_app(stateless_http=True, json_response=True, transport_security=...)` |

One helper keeps every tool to a few lines:

```python
@contextmanager
def _caller():
    with session_factory() as db:
        try:
            token = get_access_token()
            yield db, services.resolve_user_from_token(db, token.token if token else None)
        except ServiceError as exc:
            raise ToolError(str(exc)) from None  # "CODE: message"

@server.tool(annotations=ToolAnnotations(read_only_hint=True))
def get_menu(restaurant_id: str) -> MenuOut:
    """..."""
    with _caller() as (db, user):
        return services.get_menu(db, user, restaurant_id)
```

- Tools and service functions are listed in the spec's table. `update_cart_item` calls `set_cart_quantity`.
- Tools are plain `def`, so the SDK runs them in a worker thread.
- `search_restaurants` takes flat arguments and builds `SearchFilters`. `sort` stays `str`, so `services` rejects bad values the same way for REST and MCP.
- Docstrings are what the model reads: say when to use each tool, that `preview_order` comes before `place_order`, and what `0` does in `update_cart_item`.
- Annotations: read-only on `search_restaurants`, `get_menu`, `view_cart`, `track_order`; destructive on `place_order`, `cancel_order`; `destructive_hint=False` on `add_to_cart` and `preview_order`.
- Transport security: hosts `localhost:*`, `127.0.0.1:*`, `[::1]:*` plus the host of `public_base_url`, both bare and with `:*`; origins the `http://` localhost forms plus the origin of `public_base_url`.
- Imports: `from mcp.server import MCPServer`, `from mcp.types import ToolAnnotations`, `from mcp.server.mcpserver.exceptions import ToolError`.

### 4. `backend/main.py`
```python
mcp_server = create_mcp_server(SessionLocal)
mcp_app = create_mcp_app(mcp_server)

# in lifespan, after create_all:
    async with mcp_server.session_manager.run():
        yield

# after the routers:
app.router.routes.extend(Route(r.path, endpoint=mcp_app) for r in mcp_app.routes)
```

### 5. `backend/tests/test_mcp.py`
- Fixtures: reuse `sessions` from `test_search.py`. For each test, build a server with `create_mcp_server(sessions)` and use `with TestClient(create_mcp_app(server), base_url="http://localhost:8000")`, which runs the session manager.
- Helpers: `token(...)` via `services.create_eval_user`; `call(client, token, tool, **args)` posting JSON-RPC `tools/call`.
- Reuse constants `CLOSED_DISH`, `OTHER_DISH` (`test_cart.py`), `INJECTED`, `INJECTION_MARKERS` (`test_search.py`).
- Cases, one per automated Definition of done item:
  - 401 with no token, a wrong token and an expired token
  - `tools/list`: nine tools, input and output schemas, no `user_id`
  - search → add → preview → place → track, with `structuredContent`; timestamps carry a timezone
  - `update_cart_item` changes and removes; `cancel_order` works
  - made-up confirmation id creates no order
  - allergen, diet, closed-restaurant errors contain the code
  - above ₹2,000 the first `place_order` asks again
  - two tokens, separate carts; extra `user_id` ignored
  - no injected text from search or the six restaurants' menus
  - public host accepted (`monkeypatch` `public_base_url` before building), other host 421
  - `main.app` has the `/mcp` route

### 6. `README.md`
Start the server (`pip install -r requirements.txt`, `python -m backend.seed`, `uvicorn backend.main:app`), get a token from `/api/eval/token`, then:

- **MCP Inspector:** `npx @modelcontextprotocol/inspector`, Streamable HTTP, URL, `Authorization` header
- **Cursor:** `.cursor/mcp.json` with `url` and `headers`
- **Claude Desktop:** `npx mcp-remote <url> --header "Authorization:${AUTH_HEADER}"`, with the header value in `env`

Use placeholder tokens only. State the two known limits from the spec.

## Verification
1. `pytest backend/tests`: new and existing tests pass.
2. Live: start `uvicorn` against a temporary database in the scratchpad, then run a script using the SDK's own client (`streamable_http_client` + `ClientSession`) for a real handshake, tool list and one full order. This client also checks results against the output schemas, but not the date format. Stop the server afterwards.
3. Manual, by you: connect MCP Inspector and place an order. This is the check that covers the date format.

## Out of scope
OAuth, `/api/chat`, frontend.
