# Twiggy Genie

Agentic food ordering across 6 Indian cities, usable from an MCP client. Diet, allergen, closed-restaurant and confirmation rules are enforced in `backend/services.py`.

## Run the server

```bash
pip install -r requirements.txt
python -m backend.seed
uvicorn backend.main:app
```

Settings are listed in `.env.example`.

## Get a token

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Each call creates a new user. `/api/auth/signup` and `/api/auth/login` also return tokens.

## Connect an MCP client

The server is at `http://localhost:8000/mcp` (Streamable HTTP). Every request needs `Authorization: Bearer <token>`.

### MCP Inspector

```bash
npx @modelcontextprotocol/inspector
```

Choose **Streamable HTTP**, enter the URL, and add the `Authorization` header with the value `Bearer <token>`.

### Cursor

`.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "http://localhost:8000/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```

Do not commit a real token.

### Claude Desktop

`claude_desktop_config.json`, using the `mcp-remote` bridge (needs Node.js):

```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": ["mcp-remote", "http://localhost:8000/mcp", "--header", "Authorization:${AUTH_HEADER}"],
      "env": { "AUTH_HEADER": "Bearer <token>" }
    }
  }
}
```

## Tools

`search_restaurants`, `get_menu`, `add_to_cart`, `update_cart_item`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.

Errors come back as text with a code, for example `ALLERGEN_VIOLATION: Dish D0003 contains one of your allergens`.

## Hosting

Set `PUBLIC_BASE_URL` to the address clients use. Requests to `/mcp` with any other non-local `Host` are refused.

## Known limits

- The server cannot prove that a person approved an order. An outside assistant could preview and place in one turn. Above ₹2,000 a second call is always required.
- There is no OAuth sign-in, so clients that cannot send a fixed token cannot connect.

## Tests

```bash
pytest backend/tests
```
