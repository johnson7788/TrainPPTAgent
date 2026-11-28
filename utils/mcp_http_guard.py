"""Pure-ASGI access guard for the file-system MCP server.

Implements the remediation ladder agreed in issue #22:

1. The server binds to loopback (127.0.0.1) by default; binding to a
   network-reachable interface is an explicit opt-in, not the shipped default.
2. Whenever the server is reachable off loopback, every request to the MCP
   endpoint must carry a valid bearer token (compared in constant time).
3. The Streamable-HTTP transport validates the ``Origin`` header even on
   loopback, so a browser page cannot drive the endpoint via DNS rebinding.

The guard is a standalone ASGI middleware with no FastMCP-internal
dependencies, so it works regardless of the installed FastMCP version.
"""

from __future__ import annotations

import hmac
import ipaddress
from typing import Iterable, Optional


def is_loopback(host: str) -> bool:
    """Return True if ``host`` only ever resolves to the loopback interface."""
    if not host:
        return False
    h = host.strip().strip("[]")
    if h in ("localhost",):
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        # A hostname we cannot prove is loopback is treated as non-loopback
        # (fail closed).
        return False


def _origin_allowed(origin: Optional[str], allowed_origins: Iterable[str]) -> bool:
    # No Origin header => non-browser client (CLI, agent runtime); allowed.
    if origin is None:
        return True
    return origin in set(allowed_origins)


def _token_ok(auth_header: Optional[str], expected_token: str) -> bool:
    if not expected_token:
        return False
    if not auth_header:
        return False
    prefix = "Bearer "
    if not auth_header.startswith(prefix):
        return False
    supplied = auth_header[len(prefix):]
    # Constant-time comparison to avoid leaking the token by timing.
    return hmac.compare_digest(supplied, expected_token)


class TokenOriginAuthGuard:
    """ASGI middleware enforcing bearer-token + Origin checks, fail-closed."""

    def __init__(
        self,
        app,
        *,
        bind_host: str,
        expected_token: str = "",
        allowed_origins: Iterable[str] = (),
    ):
        self.app = app
        self.loopback_only = is_loopback(bind_host)
        self.expected_token = expected_token or ""
        self.allowed_origins = tuple(allowed_origins)

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            # Pass through lifespan / websocket events untouched.
            await self.app(scope, receive, send)
            return

        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        origin = headers.get("origin")
        auth = headers.get("authorization")

        # (3) Origin check applies even on loopback (DNS-rebinding defence).
        if not _origin_allowed(origin, self.allowed_origins):
            await self._deny(send, 403, "forbidden origin")
            return

        # (2) Off loopback, a valid bearer token is mandatory.
        if not self.loopback_only and not _token_ok(auth, self.expected_token):
            await self._deny(send, 401, "missing or invalid bearer token")
            return

        await self.app(scope, receive, send)

    @staticmethod
    async def _deny(send, status: int, message: str):
        body = (f'{{"error":"{message}"}}').encode()
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
