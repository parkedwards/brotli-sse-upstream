"""Test upstream that brotli-compresses responses when the client offers `br`.

Stands in for a CDN that applies Brotli compression to `text/event-stream`
responses (as Azion's edge does). Used to regression-test that the Horizon
connector gateway negotiates its own accept-encoding instead of forwarding
the frontend client's claim (PrefectHQ/horizon#3939).

Deploy as a hosted server (entrypoint `server.py`), then point an external
connector at its `/mcp` URL. See README.md for the test procedure.
"""

from typing import Any

import brotli
from fastmcp import FastMCP
from starlette.middleware import Middleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class BrotliWhenOffered:
    """Buffer the response and brotli-compress it if the request offered br.

    Buffering the whole body before sending mirrors observed CDN behavior:
    the compressed SSE response arrives complete, but a client that cannot
    decode brotli sees bytes that never parse as SSE events.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_headers = dict(scope.get("headers") or [])
        accept_encoding = request_headers.get(b"accept-encoding", b"").decode()
        if "br" not in [token.strip() for token in accept_encoding.split(",")]:
            await self.app(scope, receive, send)
            return

        start_message: Message | None = None
        body = bytearray()

        async def buffering_send(message: Message) -> None:
            nonlocal start_message
            if message["type"] == "http.response.start":
                start_message = message
                return
            if message["type"] == "http.response.body":
                body.extend(message.get("body", b""))
                if message.get("more_body"):
                    return
                assert start_message is not None
                compressed = brotli.compress(bytes(body))
                headers = [
                    (k, v)
                    for k, v in start_message["headers"]
                    if k.lower() not in (b"content-length", b"content-encoding")
                ]
                headers.append((b"content-encoding", b"br"))
                headers.append((b"content-length", str(len(compressed)).encode()))
                await send({**start_message, "headers": headers})
                await send({"type": "http.response.body", "body": compressed})
                return
            await send(message)

        await self.app(scope, receive, buffering_send)


class BrotliFastMCP(FastMCP):
    """FastMCP that injects the compression middleware under `fastmcp run`.

    The hosted runtime launches servers via `fastmcp run server.py`, which
    offers no hook for ASGI middleware, so we add it where the CLI builds
    the app.
    """

    def http_app(self, *args: Any, middleware: list[Middleware] | None = None, **kwargs: Any):
        middleware = [*(middleware or []), Middleware(BrotliWhenOffered)]
        return super().http_app(*args, middleware=middleware, **kwargs)


mcp = BrotliFastMCP("brotli-sse-upstream")


@mcp.tool
def ping() -> str:
    """Return a constant so tools/list and tools/call have something to hit."""
    return "pong"


@mcp.tool
def echo(message: str) -> str:
    """Echo the given message back."""
    return message


if __name__ == "__main__":
    mcp.run(transport="http", host="127.0.0.1", port=8080)
