"""Shared Redis sliding-window limits for security-sensitive routes."""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import time
import uuid
from collections.abc import Sequence

from fastapi import HTTPException, Request, status

from app.core.config import settings
from app.core.redis import redis_manager
from app.observability.metrics import RATE_LIMIT_DECISIONS, RATE_LIMIT_DURATION, record_redis_unavailable
from app.observability.redis import observe_redis_operation

logger = logging.getLogger(__name__)

_CHECK_AND_INCREMENT = """
local limit = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local retry_key = ARGV[4]
if retry_key ~= '' and redis.call('EXISTS', retry_key) == 1 then return {1, 0} end
local redis_time = redis.call('TIME')
local now_ms = tonumber(redis_time[1]) * 1000 + math.floor(tonumber(redis_time[2]) / 1000)
local cutoff = now_ms - window_ms
local retry_ms = 0
for i, key in ipairs(KEYS) do
  redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
  local count = tonumber(redis.call('ZCARD', key))
  if count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local candidate = tonumber(oldest[2]) + window_ms - now_ms
    if candidate > retry_ms then retry_ms = candidate end
  end
end
if retry_ms > 0 then return {0, math.ceil(retry_ms / 1000)} end
for i, key in ipairs(KEYS) do
  redis.call('ZADD', key, now_ms, ARGV[3])
  redis.call('PEXPIRE', key, window_ms)
end
if retry_key ~= '' then redis.call('SET', retry_key, '1', 'PX', window_ms, 'NX') end
return {1, 0}
"""


def trusted_client_ip(peer_ip: str | None, forwarded_for: str | None,
                      trusted_proxies: Sequence[str] | None = None) -> str:
    """Honor X-Forwarded-For only when the direct TCP peer is explicitly trusted."""
    try:
        peer = ipaddress.ip_address(peer_ip or "")
    except ValueError:
        return "unknown"
    networks = []
    for entry in trusted_proxies if trusted_proxies is not None else settings.TRUSTED_PROXY_IPS:
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            logger.error("Ignoring invalid TRUSTED_PROXY_IPS entry")
    if not any(peer in network for network in networks) or not forwarded_for:
        return str(peer)
    chain = [part.strip() for part in forwarded_for.split(",") if part.strip()]
    current = peer
    for candidate in reversed(chain):
        if not any(current in network for network in networks):
            break
        try:
            current = ipaddress.ip_address(candidate)
        except ValueError:
            return str(peer)
    return str(current)


def _key_component(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


async def enforce_rate_limit(bucket: str, identity_parts: Sequence[str], limit: int,
                             window_seconds: int | None = None,
                             idempotency_key: str | None = None) -> tuple[bool, int]:
    """Atomically apply a shared sliding-window limit, failing closed on Redis errors."""
    metric_bucket = bucket if bucket in {"login", "authenticated-read", "admin-mutation", "order-create", "websocket"} else "other"
    started = time.perf_counter()
    client = redis_manager.client
    if client is None:
        record_redis_unavailable("rate_limit")
        RATE_LIMIT_DECISIONS.labels(bucket=metric_bucket, outcome="unavailable").inc()
        RATE_LIMIT_DURATION.labels(bucket=metric_bucket).observe(time.perf_counter() - started)
        raise RuntimeError("Shared rate limiter is unavailable")
    window = window_seconds or settings.RATE_LIMIT_WINDOW_SECONDS
    prefix = settings.RATE_LIMIT_KEY_PREFIX.rstrip(":")
    keys = [f"{prefix}:{bucket}:{_key_component(part)}" for part in identity_parts]
    try:
        async with observe_redis_operation("rate_limit"):
            result = await client.eval(
                _CHECK_AND_INCREMENT, len(keys), *keys, limit, window * 1000, uuid.uuid4().hex,
                (
                    f"{prefix}:order-retry:{_key_component(identity_parts[0] + '|' + idempotency_key)}"
                    if bucket == "order-create" and idempotency_key else ""
                ),
            )
        allowed = bool(int(result[0]))
        RATE_LIMIT_DECISIONS.labels(bucket=metric_bucket, outcome="allowed" if allowed else "rejected").inc()
        return allowed, int(result[1])
    except Exception as exc:
        logger.error("Shared rate limiter unavailable for bucket %s: %s", bucket, type(exc).__name__)
        RATE_LIMIT_DECISIONS.labels(bucket=metric_bucket, outcome="unavailable").inc()
        raise RuntimeError("Shared rate limiter is unavailable") from None
    finally:
        RATE_LIMIT_DURATION.labels(bucket=metric_bucket).observe(time.perf_counter() - started)


def rate_limited(retry_after: int) -> HTTPException:
    seconds = max(1, retry_after)
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Rate limit exceeded. Retry after the indicated interval.",
        headers={"Retry-After": str(seconds)},
    )


def rate_limit_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Shared request protection is temporarily unavailable.",
        headers={"Retry-After": "5"},
    )


async def enforce_http_policy(bucket: str, identity_parts: Sequence[str], limit: int) -> None:
    try:
        allowed, retry = await enforce_rate_limit(bucket, identity_parts, limit)
    except RuntimeError:
        raise rate_limit_unavailable() from None
    if not allowed:
        raise rate_limited(retry)


async def enforce_order_policy(user_id: int, idempotency_key: str | None) -> None:
    try:
        allowed, retry = await enforce_rate_limit(
            "order-create", [str(user_id)], settings.RATE_LIMIT_ORDER_PER_MINUTE,
            idempotency_key=idempotency_key,
        )
    except RuntimeError:
        raise rate_limit_unavailable() from None
    if not allowed:
        raise rate_limited(retry)


async def limit_login(request: Request, normalized_email: str) -> None:
    ip = trusted_client_ip(
        request.client.host if request.client else None,
        request.headers.get("x-forwarded-for"),
    )
    await enforce_http_policy("login", [f"ip:{ip}", f"account:{normalized_email}"], settings.RATE_LIMIT_LOGIN_PER_MINUTE)
