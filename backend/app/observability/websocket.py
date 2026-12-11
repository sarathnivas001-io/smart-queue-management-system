"""Small process-local WebSocket send instrumentation helpers."""

from __future__ import annotations

import time
from contextlib import asynccontextmanager

from app.observability.metrics import WS_DELIVERY_FAILURES, WS_MESSAGES_SENT, WS_SEND_DURATION, safe_ws_category


@asynccontextmanager
async def observe_websocket_send(category: object):
    """Measure server-side send completion; this does not prove client receipt."""
    label = safe_ws_category(category)
    started = time.perf_counter()
    try:
        yield
    except BaseException:
        WS_DELIVERY_FAILURES.labels(category=label).inc()
        raise
    else:
        WS_MESSAGES_SENT.labels(category=label).inc()
    finally:
        WS_SEND_DURATION.labels(category=label).observe(time.perf_counter() - started)
