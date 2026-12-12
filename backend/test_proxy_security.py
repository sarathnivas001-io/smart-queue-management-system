"""Focused proxy, client identity, scheme, metrics and WebSocket Origin tests."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from starlette.datastructures import Headers
from starlette.requests import Request

from app.core.config import Settings, settings
from app.core.proxy import (
    RenderExternalSchemeMiddleware,
    request_client_ip,
    resolve_client_ip,
    websocket_origin_allowed,
    websocket_client_ip,
)
from app.main import security_headers
from app.main import app as fastapi_app
import app.main as main_module
from app.observability.health import metrics_response
from app.observability.middleware import metrics_client_allowed
from app.observability.metrics_security import validate_exposition
from app.routers import websocket as websocket_router


def production_settings(**overrides):
    values = {
        "DATABASE_URL": "postgresql+asyncpg://synthetic:synthetic@127.0.0.1/sqms_test_proxy",
        "SECRET_KEY": "s" * 64,
        "ENVIRONMENT": "production",
        "DEBUG": False,
        "CORS_ALLOWED_ORIGINS": ["https://app.sqms.test"],
        "ALLOWED_HOSTS": ["api.sqms.test"],
        "PROXY_MODE": "trusted_cidrs",
        "TRUSTED_PROXY_IPS": ["10.0.0.0/8"],
        "FORWARDED_ALLOW_IPS": "127.0.0.1,::1",
        "REDIS_SINGLE_USE_TICKETS": True,
        "REDIS_TICKET_FAIL_CLOSED": True,
        "RATE_LIMIT_ENABLED": True,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def expect_invalid(label, **overrides):
    try:
        production_settings(**overrides)
    except (ValueError, TypeError):
        return
    raise AssertionError(f"Unsafe production configuration accepted: {label}")


def make_request(peer, forwarded=()):
    headers = [(b"host", b"api.sqms.test")]
    headers.extend((b"x-forwarded-for", item.encode()) for item in forwarded)
    return Request({
        "type": "http", "http_version": "1.1", "method": "GET",
        "scheme": "http", "path": "/metrics", "raw_path": b"/metrics",
        "query_string": b"", "headers": headers,
        "client": (peer, 12345), "server": ("api.sqms.test", 80),
    })


class FakeWebSocket:
    def __init__(self, origins=()):
        self.client = SimpleNamespace(host="203.0.113.50")
        self.headers = Headers(raw=[(b"origin", value.encode()) for value in origins])
        self.closes = []

    async def close(self, code, reason):
        self.closes.append((code, reason))


async def test_proxy_scheme_and_origin():
    original = (settings.PROXY_MODE, settings.ENVIRONMENT, list(settings.CORS_ALLOWED_ORIGINS))
    settings.PROXY_MODE = "render_conservative"
    captured = []

    async def capture(scope, receive, send):
        captured.append(scope["scheme"])

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(_message):
        return None

    try:
        middleware = RenderExternalSchemeMiddleware(capture)
        http_scope = {"type": "http", "scheme": "http", "headers": [(b"x-forwarded-proto", b"http")]}
        ws_scope = {"type": "websocket", "scheme": "ws", "headers": [(b"x-forwarded-proto", b"http")]}
        await middleware(http_scope, receive, send)
        await middleware(ws_scope, receive, send)
        assert captured == ["https", "wss"]

        allowed = ["https://app.sqms.test"]
        assert websocket_origin_allowed([allowed[0]], production=True, allowed_origins=allowed)
        assert not websocket_origin_allowed(["https://evil.sqms.test"], production=True, allowed_origins=allowed)
        assert not websocket_origin_allowed([allowed[0], allowed[0]], production=True, allowed_origins=allowed)
        assert not websocket_origin_allowed([], production=True, allowed_origins=allowed)
        assert websocket_origin_allowed([], production=False, allowed_origins=allowed)

        settings.ENVIRONMENT = "production"
        settings.CORS_ALLOWED_ORIGINS = allowed
        denied = FakeWebSocket(["https://evil.sqms.test"])
        with patch.object(websocket_router, "enforce_rate_limit", new=AsyncMock(return_value=(True, 0))) as limiter:
            await websocket_router._handle_websocket_connection(denied, "not-used", db=None)
        assert denied.closes == [(1008, "WebSocket origin not allowed")]
        limiter.assert_awaited_once()

        allowed_missing_ticket = FakeWebSocket(allowed)
        with patch.object(websocket_router, "enforce_rate_limit", new=AsyncMock(return_value=(True, 0))):
            await websocket_router._handle_websocket_connection(allowed_missing_ticket, None, db=None)
        assert allowed_missing_ticket.closes == [(1008, "Missing authentication ticket")]
    finally:
        settings.PROXY_MODE, settings.ENVIRONMENT, settings.CORS_ALLOWED_ORIGINS = original


async def test_actual_render_http_scheme():
    original = (
        settings.PROXY_MODE, settings.ENVIRONMENT,
        list(settings.ALLOWED_HOSTS), list(settings.CORS_ALLOWED_ORIGINS),
    )
    settings.PROXY_MODE = "render_conservative"
    settings.ENVIRONMENT = "production"
    settings.ALLOWED_HOSTS[:] = ["api.sqms.test"]
    settings.CORS_ALLOWED_ORIGINS[:] = ["https://app.sqms.test"]
    sent = []
    first_receive = True

    async def receive():
        nonlocal first_receive
        if first_receive:
            first_receive = False
            return {"type": "http.request", "body": b"", "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1", "method": "GET", "scheme": "http",
        "server": ("internal-render-peer", 10000), "client": ("10.0.0.7", 1234),
        "root_path": "", "path": "/health", "raw_path": b"/health", "query_string": b"",
        "headers": [
            (b"host", b"api.sqms.test"),
            (b"x-forwarded-proto", b"http"),
            (b"x-forwarded-for", b"127.0.0.1"),
        ],
    }
    try:
        await fastapi_app(scope, receive, send)
        start = next(message for message in sent if message["type"] == "http.response.start")
        headers = {key.lower(): value for key, value in start["headers"]}
        assert start["status"] == 200
        assert headers[b"strict-transport-security"] == b"max-age=31536000; includeSubDomains"
    finally:
        settings.PROXY_MODE, settings.ENVIRONMENT = original[:2]
        settings.ALLOWED_HOSTS[:] = original[2]
        settings.CORS_ALLOWED_ORIGINS[:] = original[3]


async def main():
    # Direct and Render modes never use caller-provided XFF values.
    assert resolve_client_ip("203.0.113.9", ["127.0.0.1"], mode="direct") == "203.0.113.9"
    assert resolve_client_ip("203.0.113.9", ["127.0.0.1"], mode="render_conservative") == "203.0.113.9"

    # Explicit CIDR mode walks a trusted chain from the socket peer inward;
    # the caller-controlled leftmost value cannot override the edge-appended IP.
    assert resolve_client_ip(
        "10.0.0.2", ["198.51.100.99, 203.0.113.5, 10.0.0.3"],
        mode="trusted_cidrs", trusted_proxies=["10.0.0.0/8"],
    ) == "203.0.113.5"
    assert resolve_client_ip(
        "fd00::2", ["2001:db8::5, fd00::3"],
        mode="trusted_cidrs", trusted_proxies=["fd00::/8"],
    ) == "2001:db8::5"
    assert resolve_client_ip(
        "203.0.113.9", ["127.0.0.1"], mode="trusted_cidrs", trusted_proxies=["10.0.0.0/8"]
    ) == "203.0.113.9"
    for bad in (["bad, 203.0.113.5"], ["198.51.100.1,,203.0.113.5"], ["203.0.113.5%eth0"]):
        assert resolve_client_ip(
            "10.0.0.2", bad, mode="trusted_cidrs", trusted_proxies=["10.0.0.0/8"]
        ) == "10.0.0.2"
    assert resolve_client_ip(
        "10.0.0.2", ["198.51.100.1", "203.0.113.5"],
        mode="trusted_cidrs", trusted_proxies=["10.0.0.0/8"],
    ) == "10.0.0.2"
    print("[PASS] direct/Render modes ignore spoofed forwarding; CIDR mode safely resolves IPv4/IPv6 chains")

    production_settings()
    production_settings(PROXY_MODE="render_conservative", TRUSTED_PROXY_IPS=[], RENDER=True,
                       RENDER_SERVICE_ID="srv-test", RENDER_EXTERNAL_HOSTNAME="api.sqms.test",
                       RENDER_EXTERNAL_URL="https://api.sqms.test")
    expect_invalid("malformed CIDR", TRUSTED_PROXY_IPS=["not-a-network"])
    expect_invalid("noncanonical CIDR", TRUSTED_PROXY_IPS=["10.0.0.1/8"])
    expect_invalid("IPv4 catch-all", TRUSTED_PROXY_IPS=["0.0.0.0/0"])
    expect_invalid("IPv6 catch-all", TRUSTED_PROXY_IPS=["::/0"])
    expect_invalid("proxy mode conflict", PROXY_MODE="direct")
    expect_invalid("CIDR mode without CIDRs", PROXY_MODE="trusted_cidrs", TRUSTED_PROXY_IPS=[])
    expect_invalid("wildcard Uvicorn forwarded trust", FORWARDED_ALLOW_IPS="*")
    expect_invalid("malformed Uvicorn forwarded trust", FORWARDED_ALLOW_IPS="127.0.0.1,not-an-ip")
    expect_invalid("mixed Uvicorn wildcard trust", FORWARDED_ALLOW_IPS="*,127.0.0.1")
    expect_invalid("non-loopback Uvicorn forwarded trust", FORWARDED_ALLOW_IPS="10.0.0.1")
    expect_invalid("wildcard host", ALLOWED_HOSTS=["*"])
    expect_invalid("CORS origin with path", CORS_ALLOWED_ORIGINS=["https://app.sqms.test/path"])
    expect_invalid("missing Render markers", PROXY_MODE="render_conservative", TRUSTED_PROXY_IPS=[])
    render = {
        "PROXY_MODE": "render_conservative", "TRUSTED_PROXY_IPS": [], "RENDER": True,
        "RENDER_SERVICE_ID": "srv-test", "RENDER_EXTERNAL_HOSTNAME": "api.sqms.test",
        "RENDER_EXTERNAL_URL": "https://api.sqms.test",
    }
    expect_invalid("Render URL host mismatch", **{**render, "RENDER_EXTERNAL_URL": "https://other.sqms.test"})
    expect_invalid("Render URL path", **{**render, "RENDER_EXTERNAL_URL": "https://api.sqms.test/path"})
    expect_invalid("public metrics in Render mode", **{**render, "METRICS_ENABLED": True})
    print("[PASS] production proxy mode, CIDR, wildcard, Render marker, host, CORS, and metrics guards")

    # Metrics authorization uses the same normalized client-identity policy.
    prior = (settings.PROXY_MODE, list(settings.METRICS_ALLOWED_NETWORKS), settings.METRICS_ENABLED)
    try:
        settings.PROXY_MODE = "render_conservative"
        http_identity = request_client_ip(make_request("203.0.113.50", ["127.0.0.1"]))
        ws_identity = websocket_client_ip(FakeWebSocket(["https://app.sqms.test"]))
        assert http_identity == ws_identity == "203.0.113.50"
        settings.METRICS_ALLOWED_NETWORKS = ["127.0.0.1/32"]
        settings.METRICS_ENABLED = True
        assert not metrics_client_allowed(make_request("203.0.113.9", ["127.0.0.1"]))
        assert metrics_client_allowed(make_request("127.0.0.1", ["203.0.113.9"]))
        settings.METRICS_ENABLED = False
        try:
            await metrics_response(make_request("127.0.0.1", []))
            raise AssertionError("Disabled metrics endpoint did not return 404")
        except HTTPException as exc:
            assert exc.status_code == 404
    finally:
        settings.PROXY_MODE, settings.METRICS_ALLOWED_NETWORKS, settings.METRICS_ENABLED = prior
    print("[PASS] metrics ignores forged XFF and remains disabled by default policy")
    validate_exposition(
        '# HELP sqms_websocket_ticket_rejections_total rejects\n'
        '# TYPE sqms_websocket_ticket_rejections_total counter\n'
        'sqms_websocket_ticket_rejections_total{reason="origin_denied"} 1.0\n'
    )

    await test_proxy_scheme_and_origin()
    print("[PASS] configured HTTPS/WSS scheme and exact/missing/duplicate WebSocket Origin policy")
    await test_actual_render_http_scheme()
    print("[PASS] integrated Render scheme normalization emits HSTS despite spoofed X-Forwarded-Proto")

    # Production HSTS follows only the trusted ASGI scheme set by validated
    # deployment configuration; arbitrary X-Forwarded-Proto is never consulted.
    prior_env = settings.ENVIRONMENT
    try:
        settings.ENVIRONMENT = "production"
        req = Request({
            "type": "http", "http_version": "1.1", "method": "GET", "scheme": "https",
            "path": "/", "raw_path": b"/", "query_string": b"", "headers": [(b"host", b"api.sqms.test")],
            "client": ("203.0.113.10", 1234), "server": ("api.sqms.test", 443),
        })
        from starlette.responses import Response

        response = await security_headers(req, lambda _request: _response())
        assert response.headers.get("Strict-Transport-Security") == "max-age=31536000; includeSubDomains"
    finally:
        settings.ENVIRONMENT = prior_env
    print("[PASS] production HSTS uses validated HTTPS scheme")

    # Startup and shutdown still initialize and release the existing Redis
    # runtime cleanly; no external Redis service is touched by this unit check.
    with patch.object(main_module, "start_resource_sampler") as start_sampler, \
         patch.object(main_module, "stop_resource_sampler") as stop_sampler, \
         patch.object(main_module.redis_manager, "init", new=AsyncMock(return_value=True)) as redis_init, \
         patch.object(main_module.redis_manager, "close", new=AsyncMock()) as redis_close, \
         patch.object(main_module.connection_manager, "disconnect_all", new=AsyncMock()) as disconnect_all:
        async with fastapi_app.router.lifespan_context(fastapi_app):
            pass
    redis_init.assert_awaited_once()
    redis_close.assert_awaited_once()
    disconnect_all.assert_awaited_once()
    start_sampler.assert_called_once()
    stop_sampler.assert_called_once()
    print("[PASS] application lifespan starts and closes Redis and background resources")


async def _response():
    from starlette.responses import Response
    return Response("ok")


if __name__ == "__main__":
    asyncio.run(main())
