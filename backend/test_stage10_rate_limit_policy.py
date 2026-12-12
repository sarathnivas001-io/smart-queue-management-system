"""Deterministic G18 unit coverage without a PostgreSQL or Redis dependency."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).parent))

from app.core import rate_limit
from app.core.config import Settings
from app.core.rate_limit import enforce_rate_limit, rate_limited, trusted_client_ip
from app.core.security import create_websocket_ticket
from app.routers import websocket as websocket_router


class AtomicFakeRedis:
    def __init__(self):
        self.values = {}
        self.retries = set()
        self.lock = asyncio.Lock()

    async def eval(self, _script, key_count, *args):
        keys = args[:key_count]
        limit, window = int(args[key_count]), int(args[key_count + 1]) // 1000
        retry_key = args[key_count + 3]
        async with self.lock:
            if retry_key and retry_key in self.retries:
                return [1, 0]
            exceeded = [key for key in keys if self.values.get(key, 0) >= limit]
            if exceeded:
                return [0, window]
            for key in keys:
                self.values[key] = self.values.get(key, 0) + 1
            if retry_key:
                self.retries.add(retry_key)
            return [1, 0]


async def main():
    original_client = rate_limit.redis_manager.client
    fake = AtomicFakeRedis()
    rate_limit.redis_manager._client = fake

    # Sliding-window threshold is exact and retry information is surfaced.
    attempts = [await enforce_rate_limit("login", ["ip:192.0.2.1", "account:a@example.test"], 5) for _ in range(6)]
    assert [allowed for allowed, _ in attempts] == [True] * 5 + [False]
    assert attempts[-1][1] >= 1
    response = rate_limited(attempts[-1][1])
    assert response.status_code == 429 and response.headers["Retry-After"] == str(attempts[-1][1])

    # Atomic shared buckets permit exactly N requests under contention.
    fake.values.clear()
    concurrent = await asyncio.gather(*[
        enforce_rate_limit("order-create", ["user:42"], 10) for _ in range(50)
    ])
    assert sum(allowed for allowed, _ in concurrent) == 10

    # The same customer's legitimate order replay does not consume a second slot.
    fake.values.clear()
    fake.retries.clear()
    first = await enforce_rate_limit("order-create", ["user:42"], 1, idempotency_key="stable-key")
    replay = await enforce_rate_limit("order-create", ["user:42"], 1, idempotency_key="stable-key")
    another_order = await enforce_rate_limit("order-create", ["user:42"], 1, idempotency_key="new-key")
    assert first[0] and replay[0] and not another_order[0]

    # Keys contain only one-way digests, not email/IP material.
    keys = " ".join(fake.values)
    assert "example.test" not in keys and "192.0.2.1" not in keys

    # Forwarded identity is ignored for untrusted peers and parsed from the
    # right only when the direct peer matches the configured proxy network.
    assert trusted_client_ip("203.0.113.4", "198.51.100.8", ["10.0.0.0/8"]) == "203.0.113.4"
    assert trusted_client_ip("10.0.0.1", "198.51.100.8, 10.0.0.2", ["10.0.0.0/8"]) == "198.51.100.8"
    assert trusted_client_ip("10.0.0.1", "bad-ip", ["10.0.0.0/8"]) == "10.0.0.1"

    # Production startup rejects unsafe secrets, wildcard origins, missing
    # proxy declarations, and disabled security-critical shared enforcement.
    production = {
        "DATABASE_URL": "postgresql+asyncpg://synthetic:synthetic@127.0.0.1/sqms_test_config",
        "SECRET_KEY": "x" * 64,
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
    Settings(**production)
    rejected_configs = (
        {"SECRET_KEY": "replace-with-a-random-secret-that-is-long-enough"},
        {"DEBUG": True},
        {"CORS_ALLOWED_ORIGINS": ["*"]},
        {"TRUSTED_PROXY_IPS": []},
        {"RATE_LIMIT_ENABLED": False},
        {"REDIS_TICKET_FAIL_CLOSED": False},
    )
    for override in rejected_configs:
        try:
            Settings(**{**production, **override})
            raise AssertionError(f"Unsafe production configuration was accepted: {tuple(override)}")
        except ValueError:
            pass

    rate_limit.redis_manager._client = None
    try:
        await enforce_rate_limit("read", ["user:42"], 120)
        raise AssertionError("Missing Redis must fail closed")
    except RuntimeError:
        pass

    # A valid WebSocket ticket must hit the G18 shared connection limiter
    # before the separate single-use ticket store can classify Redis outage
    # as an authentication-policy violation.
    prior_enabled = websocket_router.settings.RATE_LIMIT_ENABLED
    websocket_router.settings.RATE_LIMIT_ENABLED = True

    class OutageSocket:
        client = SimpleNamespace(host="127.0.0.1")
        headers = {}

        def __init__(self):
            self.closes = []

        async def close(self, code, reason):
            self.closes.append((code, reason))

    outage_socket = OutageSocket()
    try:
        with patch.object(websocket_router, "enforce_rate_limit", new=AsyncMock(side_effect=RuntimeError("Redis down"))), \
             patch.object(websocket_router.redis_manager, "consume_ticket", new=AsyncMock(return_value=True)) as consume:
            await websocket_router._handle_websocket_connection(
                outage_socket,
                create_websocket_ticket(42, expires_seconds=30),
                db=None,
            )
        assert outage_socket.closes and outage_socket.closes[0][0] == 1013
        consume.assert_not_awaited()
    finally:
        websocket_router.settings.RATE_LIMIT_ENABLED = prior_enabled

    rate_limit.redis_manager._client = original_client
    print("[PASS] G18 exact threshold and Retry-After")
    print("[PASS] G18 atomic concurrent bucket")
    print("[PASS] G18 idempotent retry does not consume an extra slot")
    print("[PASS] G18 privacy-preserving keys")
    print("[PASS] G18 trusted proxy identity")
    print("[PASS] G18 Redis outage fails closed")
    print("[PASS] G18 WebSocket Redis outage closes with 1013 before ticket consumption")
    print("[PASS] G19 production configuration rejects unsafe security settings")


if __name__ == "__main__":
    asyncio.run(main())
