"""Refuse regression helpers that could reach persistent application services."""

import os
from urllib.parse import urlsplit


def require_isolated_test_api_base() -> str:
    """Require an explicitly configured loopback test API on a non-default port."""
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
    ):
        raise RuntimeError("SQMS_TEST_API_BASE must be a credential-free loopback URL on an explicit non-default port.")
    return value.rstrip("/")
