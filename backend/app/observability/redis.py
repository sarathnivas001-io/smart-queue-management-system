"""Redis operation measurement without creating clients or changing retry policy."""

from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager

from app.observability.metrics import (
    REDIS_OPERATION_DURATION,
    REDIS_OPERATIONS,
    record_redis_error,
    metrics_collection_enabled,
    safe_redis_operation,
    set_redis_state,
)


@asynccontextmanager
async def observe_redis_operation(operation: str, *, subscriber_connected: bool | None = None):
    operation = safe_redis_operation(operation)
    if not metrics_collection_enabled():
        yield
        return
    started = time.perf_counter()
    try:
        yield
    except asyncio.CancelledError:
        REDIS_OPERATIONS.labels(operation=operation, outcome="cancelled").inc()
        raise
    except Exception as exc:
        record_redis_error(operation, exc)
        if subscriber_connected is not None:
            set_redis_state(False, False)
        raise
    else:
        REDIS_OPERATIONS.labels(operation=operation, outcome="success").inc()
        if subscriber_connected is not None:
            set_redis_state(True, subscriber_connected)
    finally:
        REDIS_OPERATION_DURATION.labels(operation=operation).observe(time.perf_counter() - started)
