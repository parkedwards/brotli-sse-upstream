# brotli-sse-upstream

Test upstream for the connector-gateway `accept-encoding` fix
([PrefectHQ/horizon#3939](https://github.com/PrefectHQ/horizon/pull/3939)).

A plain FastMCP server with two trivial tools, plus ASGI middleware that
brotli-compresses any response whose request offered `br` in
`Accept-Encoding`. This mimics a CDN that compresses `text/event-stream`,
which is the upstream behavior that hung connector gateways: the gateway
forwarded the frontend client's `accept-encoding: ... br ...` upstream,
received brotli bytes its httpx cannot decode, and blocked until the Lambda
timed out.

## Test procedure (dev)

1. Deploy this repo as a hosted server in dev (entrypoint `server.py`).
   Sanity-check it directly:

   ```sh
   # plain: normal SSE
   curl -s https://<hosted-server>/mcp -X POST \
     -H 'content-type: application/json' \
     -H 'accept: application/json, text/event-stream' \
     -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"probe","version":"0"}}}'

   # offering br: response comes back content-encoding: br (binary)
   curl -s -D - -o /dev/null https://<hosted-server>/mcp -X POST \
     -H 'content-type: application/json' \
     -H 'accept: application/json, text/event-stream' \
     -H 'accept-encoding: br' \
     -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"probe","version":"0"}}}'
   ```

2. Create an **external connector** in dev pointing at the hosted server's
   `/mcp` URL.

3. Hit the *connector* endpoint with a brotli-advertising client. No MCP
   session is needed — the trigger is purely the request header:

   ```sh
   curl -s --max-time 30 https://<connector>.dev-host/mcp -X POST \
     -H 'authorization: Bearer <token>' \
     -H 'content-type: application/json' \
     -H 'accept: application/json, text/event-stream' \
     -H 'accept-encoding: gzip, deflate, br, zstd' \
     -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
   ```

   - **Unfixed gateway image**: hangs until the gateway times out (~3 min).
   - **Fixed image** (gateway no longer forwards `accept-encoding`): fast
     200 with the two tools.

   Re-run without the `accept-encoding` header as a control — it succeeds
   on both images.

## Run locally

```sh
pip install -r requirements.txt
python server.py   # serves http://127.0.0.1:8080/mcp
```
