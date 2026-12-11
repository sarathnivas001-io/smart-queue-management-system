"""Refuse regression helpers that could reach persistent application services."""

import itertools
import os
from urllib.parse import urlsplit

_test_client_ip_sequence = itertools.count(2)


def next_test_client_ip() -> str:
    """Return an isolated synthetic client address for non-policy WS fixtures.

    Tests of the shared source-IP limit must continue to use an explicit common
    address rather than this helper.
    """
    value = next(_test_client_ip_sequence)
    third = (value - 2) // 254
    fourth = (value - 2) % 254 + 1
    return f"127.0.{third}.{fourth}"


def require_isolated_test_api_base() -> str:
    """Require the isolated, version-prefixed loopback test API endpoint."""
    value = os.environ.get("SQMS_TEST_API_BASE")
    if not value:
        raise RuntimeError("SQMS_TEST_API_BASE must explicitly target an isolated local test API.")
    parsed = urlsplit(value)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.port in (None, 8000)
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path.rstrip("/") != "/api/v1"
    ):
        raise RuntimeError(
            "SQMS_TEST_API_BASE must be a credential-free loopback URL on an explicit non-default port, "
            "ending in exactly /api/v1."
        )
    return value.rstrip("/")


async def run_with_app_lifespan(app, test_awaitable):
    """Run a legacy in-process ASGI suite with the real application startup/shutdown lifecycle."""
    async with app.router.lifespan_context(app):
        return await test_awaitable
