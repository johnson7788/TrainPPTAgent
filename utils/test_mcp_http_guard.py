"""Tests for the MCP HTTP access guard (issue #22 hardening).

Run: python -m pytest utils/test_mcp_http_guard.py   (or: python utils/test_mcp_http_guard.py)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from mcp_http_guard import TokenOriginAuthGuard, is_loopback, _token_ok

ALLOWED = ("http://localhost:8000", "http://127.0.0.1:8000")


async def _ok(request):
    return PlainTextResponse("reached")


def _app():
    return Starlette(routes=[Route("/mcp", _ok, methods=["GET", "POST"])])


def test_loopback_allows_without_token():
    c = TestClient(TokenOriginAuthGuard(_app(), bind_host="127.0.0.1", allowed_origins=ALLOWED))
    assert c.get("/mcp").status_code == 200
    assert c.get("/mcp", headers={"Origin": "http://localhost:8000"}).status_code == 200


def test_origin_enforced_even_on_loopback():
    c = TestClient(TokenOriginAuthGuard(_app(), bind_host="127.0.0.1", allowed_origins=ALLOWED))
    assert c.get("/mcp", headers={"Origin": "http://evil.example"}).status_code == 403


def test_network_requires_token():
    c = TestClient(TokenOriginAuthGuard(_app(), bind_host="0.0.0.0", expected_token="s3cret", allowed_origins=ALLOWED))
    assert c.get("/mcp").status_code == 401
    assert c.get("/mcp", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert c.get("/mcp", headers={"Authorization": "Bearer s3cret"}).status_code == 200


def test_network_token_plus_bad_origin_blocked():
    c = TestClient(TokenOriginAuthGuard(_app(), bind_host="0.0.0.0", expected_token="s3cret", allowed_origins=ALLOWED))
    r = c.get("/mcp", headers={"Authorization": "Bearer s3cret", "Origin": "http://evil.example"})
    assert r.status_code == 403


def test_is_loopback():
    assert is_loopback("127.0.0.1") and is_loopback("localhost") and is_loopback("::1")
    assert not is_loopback("0.0.0.0") and not is_loopback("192.168.1.10")


def test_empty_expected_token_rejects():
    assert not _token_ok("Bearer x", "")


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print(f"\nALL GREEN ({len(fns)}/{len(fns)})")
