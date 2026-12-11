"""
Redis Connection & Distributed Event Broadcasting Manager.

Provides:
1. Asynchronous Redis client management with connection pooling.
2. Redis Pub/Sub publisher for horizontal multi-worker WebSocket event distribution.
3. Background Pub/Sub listener task with resilient automatic reconnection,
   bounded exponential backoff, and jitter.
4. Event deduplication protection using event_id and a configurable time window
   to prevent duplicate deliveries to local WebSocket connections.
5. Single-use WebSocket ticket replay prevention via atomic Redis SET NX with expiration
   and configurable fail-closed / fail-open security policy.
6. Resilient fault tolerance: connection drops or Redis outages do not crash
   the application or compromise committed PostgreSQL database transactions.
"""

import asyncio
from collections import OrderedDict
from collections.abc import Sequence
from datetime import datetime, timezone
import json
import logging
import random
import time
from typing import Any
import uuid

import redis.asyncio as aioredis
from redis.exceptions import ConnectionError as RedisConnectionError, RedisError

from app.core.config import settings
from app.core.websocket import connection_manager
from app.observability.metrics import (
    REDIS_PUBLICATION_FAILURES,
    REDIS_RECONNECTS,
    record_redis_error,
    record_redis_unavailable,
    set_redis_state,
)
from app.observability.redis import observe_redis_operation

logger = logging.getLogger(__name__)


SUPPORTED_EVENT_TYPES: set[str] = {
    "order.created",
    "order.status_changed",
    "order.cancelled",
    "queue.updated",
    "worker.fanout",
    "dual.worker.test",
    "perf.test",
    "assignment.revoked",
    "user.privilege_changed",
}


def _mask_redis_url(url: str) -> str:
    """Masks password in Redis URL for safe logging."""
    if "@" in url:
        prefix, rest = url.split("@", 1)
        scheme_user = prefix.split(":", 2)
        if len(scheme_user) == 3:
            return f"{scheme_user[0]}:{scheme_user[1]}:****@{rest}"
        return f"{prefix.split(':')[0]}://****@{rest}"
    return url


class RedisManager:
    """
    Manages Redis connection pooling, Pub/Sub broadcasting, background listening,
    event deduplication, and single-use ticket replay protection.
    """

    def __init__(
        self,
        conn_manager: Any | None = None,
        dedup_window_seconds: int | None = None,
        dedup_max_entries: int | None = None,
    ) -> None:
        self._conn_mgr = conn_manager or connection_manager
        self._client: aioredis.Redis | None = None
        self._pubsub: aioredis.client.PubSub | None = None
        self._listener_task: asyncio.Task | None = None
        self._is_connected: bool = False
        self._url: str = settings.REDIS_URL
        self._channel: str = settings.REDIS_EVENTS_CHANNEL
        self._custom_client: bool = False
        self._stopping: bool = False
        self._lock = asyncio.Lock()

        # Reconnect parameters
        self._initial_backoff: float = 0.5
        self._max_backoff: float = 30.0
        self._backoff_factor: float = 2.0
        self._reconnect_attempts: int = 0
        self._current_backoff: float = self._initial_backoff

        # Deduplication cache: event_id -> monotonic_timestamp
        self._dedup_window_seconds: int = (
            dedup_window_seconds
            if dedup_window_seconds is not None
            else settings.EVENT_DEDUPLICATION_WINDOW_SECONDS
        )
        self._dedup_max_entries: int = (
            dedup_max_entries
            if dedup_max_entries is not None
            else settings.EVENT_DEDUPLICATION_MAX_ENTRIES
        )
        self._seen_events: OrderedDict[str, float] = OrderedDict()

    @property
    def client(self) -> aioredis.Redis | None:
        return self._client

    @property
    def is_connected(self) -> bool:
        return self._is_connected

    @property
    def channel(self) -> str:
        return self._channel

    @property
    def reconnect_attempts(self) -> int:
        return self._reconnect_attempts

    @property
    def dedup_cache_size(self) -> int:
        return len(self._seen_events)

    def is_duplicate_event(self, event_id: str) -> bool:
        """
        Checks if event_id has already been processed within the deduplication window.
        """
        now = time.monotonic()
        ts = self._seen_events.get(event_id)
        if ts is not None:
            if now - ts <= self._dedup_window_seconds:
                return True
            # Expired
            self._seen_events.pop(event_id, None)
        return False

    def record_event(self, event_id: str) -> None:
        """
        Records an event_id in the bounded deduplication cache, pruning expired entries.
        """
        now = time.monotonic()
        self._seen_events[event_id] = now

        # Prune expired entries
        cutoff = now - self._dedup_window_seconds
        expired = [k for k, v in self._seen_events.items() if v < cutoff]
        for k in expired:
            self._seen_events.pop(k, None)

        # Enforce bounded capacity
        while len(self._seen_events) > self._dedup_max_entries:
            self._seen_events.popitem(last=False)

    async def init(
        self,
        redis_url: str | None = None,
        client: Any | None = None,
        channel: str | None = None,
        start_listener: bool = True,
    ) -> bool:
        """
        Initializes the Redis client connection and background Pub/Sub listener.
        Accepts an optional custom client (e.g. FakeRedis) for testing.
        """
        async with self._lock:
            self._stopping = False
            self._reconnect_attempts = 0
            self._current_backoff = self._initial_backoff

            if channel is not None:
                self._channel = channel
            else:
                self._channel = settings.REDIS_EVENTS_CHANNEL

            if client is not None:
                self._client = client
                self._custom_client = True
                self._url = "custom://client"
            else:
                self._url = redis_url or settings.REDIS_URL
                self._custom_client = False
                try:
                    self._client = aioredis.from_url(
                        self._url,
                        decode_responses=True,
                        socket_timeout=2.0,
                        socket_connect_timeout=2.0,
                    )
                except Exception as exc:
                    record_redis_error("ping", exc)
                    logger.warning("Failed to construct Redis client", extra={"exception_type": type(exc).__name__})
                    self._is_connected = False
                    set_redis_state(False, False)
                    if start_listener:
                        await self._start_listener_locked()
                    return False

            # Ping to verify initial connectivity
            try:
                async with observe_redis_operation("ping"):
                    await self._client.ping()
                self._is_connected = True
                set_redis_state(True, False)
                logger.info("Connected to Redis successfully")
            except Exception as exc:
                logger.warning(
                    "Redis ping failed. Distributed broadcasting degraded; local fallback active.",
                    extra={"exception_type": type(exc).__name__},
                )
                self._is_connected = False
                set_redis_state(False, False)

            # Start background listener if requested (even if disconnected, so it reconnects automatically)
            if start_listener:
                await self._start_listener_locked()

            return self._is_connected

    async def _start_listener_locked(self) -> None:
        """Starts the background listener task if not already running. Must be called under self._lock."""
        if self._listener_task and not self._listener_task.done():
            return

        if self._is_connected and self._client is not None:
            try:
                self._pubsub = self._client.pubsub()
                async with observe_redis_operation("pubsub_subscribe", subscriber_connected=True):
                    await self._pubsub.subscribe(self._channel)
                logger.info("Subscribed to Redis channel '%s'", self._channel)
            except Exception as exc:
                logger.warning("Initial Redis Pub/Sub subscription failed", extra={"exception_type": type(exc).__name__})
                self._is_connected = False
                set_redis_state(False, False)

        self._listener_task = asyncio.create_task(
            self._listen_loop(),
            name=f"redis-pubsub-listener-{self._channel}",
        )
        logger.info("Started Redis Pub/Sub background listener task for channel '%s'", self._channel)

    async def _listen_loop(self) -> None:
        """
        Background coroutine processing incoming Redis broadcast messages.
        Features bounded exponential backoff with jitter on disconnections.
        """
        logger.debug("Entering Redis Pub/Sub listen loop for channel '%s'", self._channel)

        while not self._stopping:
            try:
                # If disconnected or pubsub is missing, attempt reconnection with backoff
                if not self._is_connected or self._pubsub is None:
                    if self._stopping:
                        break
                    reconnected = await self._attempt_reconnect()
                    if not reconnected:
                        if self._stopping:
                            break
                        jitter = random.uniform(0.8, 1.2)
                        sleep_time = min(self._max_backoff, self._current_backoff) * jitter
                        self._reconnect_attempts += 1
                        logger.warning(
                            "Redis reconnection attempt %d failed for channel '%s'. Retrying in %.2fs...",
                            self._reconnect_attempts,
                            self._channel,
                            sleep_time,
                        )
                        self._current_backoff = min(
                            self._max_backoff, self._current_backoff * self._backoff_factor
                        )
                        await asyncio.sleep(sleep_time)
                        continue
                    else:
                        # Reconnection succeeded: reset backoff
                        self._current_backoff = self._initial_backoff
                        self._reconnect_attempts = 0

                async with observe_redis_operation("pubsub_read", subscriber_connected=True):
                    message = await self._pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if message is not None and message.get("type") == "message":
                    raw_data = message.get("data")
                    if raw_data:
                        await self._handle_incoming_message(raw_data)
                else:
                    await asyncio.sleep(0.01)

            except asyncio.CancelledError:
                break
            except (RedisConnectionError, RedisError) as exc:
                if self._stopping:
                    break
                self._is_connected = False
                jitter = random.uniform(0.8, 1.2)
                sleep_time = min(self._max_backoff, self._current_backoff) * jitter
                self._reconnect_attempts += 1
                logger.warning(
                    "Redis Pub/Sub listener connection lost. Reconnecting in %.2fs (attempt %d)...",
                    sleep_time,
                    self._reconnect_attempts,
                    extra={"exception_type": type(exc).__name__},
                )
                set_redis_state(False, False)
                self._current_backoff = min(
                    self._max_backoff, self._current_backoff * self._backoff_factor
                )
                await asyncio.sleep(sleep_time)
            except Exception as exc:
                if self._stopping:
                    break
                logger.warning("Unexpected Redis Pub/Sub listener error", extra={"exception_type": type(exc).__name__})
                await asyncio.sleep(0.5)

        logger.debug("Exited Redis Pub/Sub listen loop for channel '%s'", self._channel)

    async def _attempt_reconnect(self) -> bool:
        """Attempts to reconnect to Redis and re-establish the Pub/Sub subscription."""
        REDIS_RECONNECTS.inc()
        try:
            if not self._custom_client:
                if self._client:
                    try:
                        await self._client.aclose()
                    except Exception:
                        pass
                self._client = aioredis.from_url(
                    self._url,
                    decode_responses=True,
                    socket_timeout=2.0,
                    socket_connect_timeout=2.0,
                )
            if self._client is None:
                return False

            async with observe_redis_operation("reconnect_ping"):
                await self._client.ping()

            if self._pubsub:
                try:
                    await self._pubsub.aclose()
                except Exception:
                    pass
            self._pubsub = self._client.pubsub()
            async with observe_redis_operation("pubsub_subscribe", subscriber_connected=True):
                await self._pubsub.subscribe(self._channel)
            self._is_connected = True
            set_redis_state(True, True)
            logger.info(
                "Redis Pub/Sub listener successfully reconnected and resubscribed to '%s'",
                self._channel,
            )
            return True
        except Exception:
            self._is_connected = False
            set_redis_state(False, False)
            return False

    async def _handle_incoming_message(self, raw_data: str | bytes) -> None:
        """
        Parses and validates a distributed event envelope, checks for duplicate
        event_id suppression, and dispatches to locally connected user sockets.
        """
        try:
            if isinstance(raw_data, bytes):
                raw_data = raw_data.decode("utf-8")
            data = json.loads(raw_data)
        except Exception as exc:
            logger.warning("Rejected malformed Redis message (JSON parse error): %s", exc)
            return

        if not isinstance(data, dict):
            logger.warning("Rejected malformed Redis message: expected an object envelope")
            return

        event_id = data.get("event_id")
        event_type = data.get("event_type")
        recipient_user_ids = data.get("recipient_user_ids")
        payload = data.get("payload")
        staff_scope = data.get("staff_scope")

        if (
            not event_id
            or not event_type
            or not isinstance(recipient_user_ids, list)
            or not isinstance(payload, dict)
        ):
            logger.warning("Rejected malformed Redis event envelope: missing required fields")
            return

        if event_type not in SUPPORTED_EVENT_TYPES:
            logger.warning("Rejected unsupported Redis event envelope")
            return

        if event_type in {"assignment.revoked", "user.privilege_changed"}:
            reason = "Staff assignment changed" if event_type == "assignment.revoked" else "User privileges changed"
            for uid in recipient_user_ids:
                try:
                    close_user = getattr(self._conn_mgr, "disconnect_user", None)
                    if close_user is not None:
                        await close_user(int(uid), code=1008, reason=reason)
                except (ValueError, TypeError):
                    continue
            self.record_event(str(event_id))
            return

        if staff_scope is not None and (
            not isinstance(staff_scope, dict)
            or not isinstance(staff_scope.get("canteen_id"), int)
            or not isinstance(staff_scope.get("counter_id"), int)
        ):
            logger.warning("Rejected malformed staff scope in Redis event envelope")
            return

        # Deduplication check: suppress duplicates on this local worker
        if self.is_duplicate_event(str(event_id)):
            logger.debug("Duplicate Redis event suppressed by local worker")
            return

        self.record_event(str(event_id))

        # Deliver to locally connected recipients only
        delivered_count = 0
        for uid in recipient_user_ids:
            try:
                uid_int = int(uid)
                if self._conn_mgr.is_user_connected(uid_int):
                    if staff_scope is not None and not await self._staff_user_is_authorized(
                        uid_int, staff_scope["canteen_id"], staff_scope["counter_id"]
                    ):
                        continue
                    await self._conn_mgr.send_personal_message(payload, uid_int)
                    delivered_count += 1
            except (ValueError, TypeError):
                continue
            except Exception as exc:
                logger.warning("Redis event delivery failed", extra={"exception_type": type(exc).__name__})

        if delivered_count > 0:
            logger.debug("Distributed Redis event delivered to %s local connections", delivered_count)

    @staticmethod
    async def _staff_user_is_authorized(user_id: int, canteen_id: int, counter_id: int) -> bool:
        """Recheck staff scope at delivery time, so stale recipient lists cannot leak events."""
        try:
            from sqlalchemy import or_, select
            from app.database import AsyncSessionLocal
            from app.models.enums import StaffRole, UserRole
            from app.models.user import CanteenStaff, User

            async with AsyncSessionLocal() as db:
                user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
                if user is None or not user.is_active:
                    return False
                if user.role == UserRole.SUPER_ADMIN:
                    return True
                assignment = (
                    await db.execute(
                        select(CanteenStaff.id).where(
                            CanteenStaff.user_id == user_id,
                            CanteenStaff.canteen_id == canteen_id,
                            CanteenStaff.is_active.is_(True),
                            or_(CanteenStaff.counter_id.is_(None), CanteenStaff.counter_id == counter_id),
                            (CanteenStaff.staff_role == StaffRole.MANAGER)
                            if user.role == UserRole.CANTEEN_ADMIN else True,
                        ).limit(1)
                    )
                ).scalar_one_or_none()
                return assignment is not None and user.role in (UserRole.STAFF, UserRole.CANTEEN_ADMIN)
        except Exception as exc:
            logger.error("Staff event authorization recheck failed: %s", type(exc).__name__)
            return False

    async def publish_event(
        self,
        event_type: str,
        recipient_user_ids: Sequence[int],
        payload: dict[str, Any],
        staff_scope: tuple[int, int] | None = None,
    ) -> str | None:
        """
        Publishes a recipient-aware event envelope to the Redis broadcast channel.
        Falls back to local delivery if Redis is unavailable or unconfigured.
        Guarantees that database transactions are never rolled back due to notification errors.
        """
        event_id = str(uuid.uuid4())
        envelope = {
            "event_id": event_id,
            "event_type": event_type,
            "recipient_user_ids": list(recipient_user_ids),
            "payload": payload,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if staff_scope is not None:
            envelope["staff_scope"] = {"canteen_id": int(staff_scope[0]), "counter_id": int(staff_scope[1])}

        # If connected to Redis, publish over Pub/Sub
        if self._is_connected and self._client is not None:
            try:
                msg_json = json.dumps(envelope)
                async with observe_redis_operation("publish"):
                    await self._client.publish(self._channel, msg_json)
                logger.debug(
                    "Published distributed event to Redis for %s recipients",
                    len(recipient_user_ids),
                )
                return event_id
            except Exception as exc:
                REDIS_PUBLICATION_FAILURES.inc()
                logger.warning(
                    "Failed to publish Redis event; falling back to local delivery.",
                    extra={"exception_type": type(exc).__name__},
                )
                self._is_connected = False
                set_redis_state(False, False)

        # Fallback to direct local dispatch if Redis is down or unavailable
        logger.debug(
            "Executing local fallback dispatch for %s recipients",
            len(recipient_user_ids),
        )
        self.record_event(event_id)
        if event_type in {"assignment.revoked", "user.privilege_changed"}:
            reason = "Staff assignment changed" if event_type == "assignment.revoked" else "User privileges changed"
            for uid in recipient_user_ids:
                try:
                    close_user = getattr(self._conn_mgr, "disconnect_user", None)
                    if close_user is not None:
                        await close_user(int(uid), code=1008, reason=reason)
                except (ValueError, TypeError):
                    continue
            return event_id
        for uid in recipient_user_ids:
            try:
                if self._conn_mgr.is_user_connected(uid) and (
                    staff_scope is None
                    or await self._staff_user_is_authorized(uid, staff_scope[0], staff_scope[1])
                ):
                    await self._conn_mgr.send_personal_message(payload, uid)
            except Exception as local_exc:
                logger.warning(
                    "Fallback local delivery failed",
                    extra={"exception_type": type(local_exc).__name__},
                )
        return event_id

    async def consume_ticket(self, jti: str | None, exp: int | None) -> bool:
        """
        Atomically records ticket consumption in Redis using SET NX with expiration.
        Returns True if the ticket was freshly consumed.
        Returns False if the ticket has already been used (replay detected).

        If single-use enforcement is disabled: returns True.
        If single-use enforcement is enabled:
          - If Redis is unavailable or an error occurs:
            - If settings.REDIS_TICKET_FAIL_CLOSED is True: returns False (fail closed, security prioritized).
            - If settings.REDIS_TICKET_FAIL_CLOSED is False: returns True (fail open, availability prioritized).
        """
        if not settings.REDIS_SINGLE_USE_TICKETS:
            return True

        if not jti:
            return False

        if not self._is_connected or self._client is None:
            record_redis_unavailable("ticket_consume")
            if settings.REDIS_TICKET_FAIL_CLOSED:
                logger.warning(
                    "Redis unavailable for single-use ticket validation; fail-closed policy rejecting ticket",
                )
                return False
            logger.warning(
                "Redis unavailable for single-use ticket validation; configured fail-open policy is active",
            )
            return True

        try:
            now_ts = int(datetime.now(timezone.utc).timestamp())
            ttl = max(1, exp - now_ts) if exp else 60
            key = f"sqms:ticket:{jti}"
            async with observe_redis_operation("ticket_consume"):
                result = await self._client.set(key, "1", ex=ttl, nx=True)
            return bool(result)
        except Exception as exc:
            if settings.REDIS_TICKET_FAIL_CLOSED:
                logger.warning(
                    "Redis error during ticket consumption; fail-closed policy rejecting ticket",
                    extra={"exception_type": type(exc).__name__},
                )
                return False
            logger.warning(
                    "Redis error during ticket consumption; configured fail-open policy is active",
                    extra={"exception_type": type(exc).__name__},
            )
            return True

    def get_connection_status(self) -> dict[str, Any]:
        """Returns diagnostic operational metrics for Redis connectivity and event deduplication."""
        return {
            "is_connected": self._is_connected,
            "channel": self._channel,
            "url": _mask_redis_url(self._url),
            "reconnect_attempts": self._reconnect_attempts,
            "dedup_window_seconds": self._dedup_window_seconds,
            "dedup_cache_size": len(self._seen_events),
            "dedup_max_entries": self._dedup_max_entries,
            "listener_running": bool(self._listener_task and not self._listener_task.done()),
        }

    async def close(self) -> None:
        """Cleanly cancels listeners, closes Pub/Sub subscriptions, and disposes connections."""
        async with self._lock:
            self._stopping = True
            if self._listener_task and not self._listener_task.done():
                self._listener_task.cancel()
                try:
                    await self._listener_task
                except (asyncio.CancelledError, Exception):
                    pass
                self._listener_task = None

            if self._pubsub:
                try:
                    await self._pubsub.unsubscribe()
                    await self._pubsub.aclose()
                except Exception as exc:
                    logger.debug("Error closing Redis Pub/Sub", extra={"exception_type": type(exc).__name__})
                self._pubsub = None

            if self._client:
                try:
                    await self._client.aclose()
                except Exception as exc:
                    logger.debug("Error closing Redis client", extra={"exception_type": type(exc).__name__})
                self._client = None

            self._is_connected = False
            set_redis_state(False, False)
            logger.info("Redis manager shut down cleanly.")


redis_manager = RedisManager()
