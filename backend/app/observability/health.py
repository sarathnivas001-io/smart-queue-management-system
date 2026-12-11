"""Bounded, read-only liveness/readiness and metrics endpoint helpers."""

from __future__ import annotations

import asyncio

from fastapi import HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.redis import redis_manager
from app.observability.middleware import metrics_client_allowed
from app.observability.metrics import REGISTRY, record_redis_unavailable, set_redis_state
from app.observability.redis import observe_redis_operation


async def database_ready(db: AsyncSession) -> bool:
    try:
        result = await asyncio.wait_for(db.execute(text("SELECT 1")), timeout=settings.HEALTH_CHECK_TIMEOUT_SECONDS)
        return result.scalar_one() == 1
    except Exception:
        return False


async def redis_ready() -> bool:
    client = redis_manager.client
    if client is None:
        record_redis_unavailable("health")
        set_redis_state(False, redis_manager.is_connected)
        return False
    try:
        async with observe_redis_operation("health"):
            ok = await asyncio.wait_for(client.ping(), timeout=settings.HEALTH_CHECK_TIMEOUT_SECONDS)
        set_redis_state(bool(ok), redis_manager.is_connected)
        return bool(ok)
    except Exception:
        return False


async def readiness_result(db: AsyncSession) -> dict[str, str]:
    db_ok = await database_ready(db)
    if not db_ok:
        raise HTTPException(status_code=503, detail="Database service unavailable")
    redis_required = settings.RATE_LIMIT_ENABLED or settings.ENVIRONMENT.lower() in {"production", "prod"}
    if redis_required:
        if not await redis_ready():
            raise HTTPException(status_code=503, detail="Required service unavailable")
        redis_status = "connected"
    else:
        redis_status = "connected" if redis_manager.is_connected else "degraded"
    return {"status": "ready", "database": "connected", "redis": redis_status}


async def metrics_response(request: Request) -> Response:
    if not settings.METRICS_ENABLED:
        raise HTTPException(status_code=404, detail="Not found")
    if not metrics_client_allowed(request):
        raise HTTPException(status_code=403, detail="Metrics access denied")
    payload = generate_latest(REGISTRY)
    return Response(content=payload, media_type=CONTENT_TYPE_LATEST)
