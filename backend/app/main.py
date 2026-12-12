from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI, Depends, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.proxy import RenderExternalSchemeMiddleware
from app.core.redis import redis_manager
from app.database import get_db
from app.core.websocket import connection_manager
from app.observability.logging import configure_logging
from app.observability.middleware import request_observability_middleware
from app.observability.health import database_ready, metrics_response, readiness_result
from app.observability.metrics import set_metrics_collection_enabled, set_redis_state
from app.observability.process import start_resource_sampler, stop_resource_sampler
from app.routers.auth import router as auth_router
from app.routers.canteens import router as canteens_router
from app.routers.orders import customer_router as customer_orders_router
from app.routers.super_admin import router as super_admin_router
from app.routers.websocket import ticket_router as ws_ticket_router, ws_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan context manager managing startup and shutdown
    of Redis connectivity and background distributed Pub/Sub listener.
    """
    configure_logging()
    set_metrics_collection_enabled(settings.METRICS_COLLECTION_ENABLED)
    if settings.RESOURCE_METRICS_ENABLED and settings.METRICS_COLLECTION_ENABLED:
        start_resource_sampler(settings.RESOURCE_METRICS_INTERVAL_SECONDS)

    # Startup: Initialize Redis and background listener
    logger.info("Starting up SQMS application: initializing Redis connectivity...")
    try:
        connected = await redis_manager.init()
        set_redis_state(connected, redis_manager.is_connected and bool(redis_manager.get_connection_status()["listener_running"]))
    except Exception as exc:
        set_redis_state(False, False)
        logger.warning("Redis initialization encountered an error", extra={"exception_type": type(exc).__name__})

    try:
        yield
    finally:
        stop_resource_sampler()
        try:
            await connection_manager.disconnect_all()
        except Exception as exc:
            logger.warning("Error closing WebSocket connections during shutdown", extra={"exception_type": type(exc).__name__})
        # Shutdown: Cleanly close Redis connections and background tasks
        logger.info("Shutting down SQMS application: closing Redis connections...")
        try:
            await redis_manager.close()
            set_redis_state(False, False)
        except Exception as exc:
            logger.warning("Error during Redis shutdown", extra={"exception_type": type(exc).__name__})


app = FastAPI(
    title="Smart Queue Management System",
    version="0.1.0",
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    lifespan=lifespan,
)

# Reject unconfigured Host headers before they reach application routes.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.ALLOWED_HOSTS)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'",
    )
    if settings.ENVIRONMENT.lower() in ("production", "prod") and request.url.scheme == "https":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


@app.middleware("http")
async def observability_middleware(request, call_next):
    return await request_observability_middleware(request, call_next)

# Set up CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=settings.CORS_ALLOWED_METHODS,
    allow_headers=settings.CORS_ALLOWED_HEADERS,
    expose_headers=["Retry-After"],
)

# Register API routers
app.include_router(
    auth_router,
    prefix=f"{settings.API_V1_STR}/auth",
    tags=["Authentication"],
)
app.include_router(
    canteens_router,
    prefix=f"{settings.API_V1_STR}/canteens",
    tags=["Canteens & Counters"],
)
app.include_router(
    customer_orders_router,
    prefix=f"{settings.API_V1_STR}/orders",
    tags=["Customer Orders"],
)
app.include_router(
    super_admin_router,
    prefix=f"{settings.API_V1_STR}/super-admin",
    tags=["Super Admin"],
)
app.include_router(
    ws_ticket_router,
    prefix=f"{settings.API_V1_STR}/ws",
    tags=["WebSocket"],
)
app.include_router(
    ws_router,
    tags=["WebSocket"],
)

# Normalize only the externally configured scheme in the conservative Render
# mode. Client identity is never read from forwarded headers in that mode.
# This middleware is added last so it wraps host, CORS, HTTP and WebSocket
# handling consistently.
app.add_middleware(RenderExternalSchemeMiddleware)


@app.get("/", tags=["General"])
async def root():
    """Root endpoint welcoming users and providing documentation link."""
    return {
        "message": "Welcome to Smart Queue Management System API",
        "docs_url": "/docs",
    }


@app.get("/health", tags=["Health"], summary="Application Health Check")
async def health_check():
    """Returns application health status."""
    return {"status": "healthy"}


@app.get("/health/live", tags=["Health"], summary="Process liveness", include_in_schema=False)
async def liveness_check():
    """Confirms only that the application process can respond; it does not probe dependencies."""
    return {"status": "live"}


@app.get(
    "/health/db",
    tags=["Health"],
    summary="Database Health Check",
    responses={
        200: {
            "description": "Database connected successfully",
            "content": {
                "application/json": {
                    "example": {"status": "healthy", "database": "connected"}
                }
            },
        },
        503: {
            "description": "Database connection failed",
            "content": {
                "application/json": {
                    "example": {"detail": "Database service unavailable"}
                }
            },
        },
    },
)
async def db_health_check(db: AsyncSession = Depends(get_db)):
    """
    Verifies PostgreSQL connectivity using the SQLAlchemy asynchronous engine.
    Executes 'SELECT 1' via SQLAlchemy's text() construct.
    Returns HTTP 200 on success, or HTTP 503 if the database is unreachable.
    """
    if not await database_ready(db):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database service unavailable")
    return {"status": "healthy", "database": "connected"}


@app.get("/health/ready", tags=["Health"], summary="Dependency readiness check")
async def readiness_check(db: AsyncSession = Depends(get_db)):
    """Checks PostgreSQL and Redis when it is required by rate limiting/security."""
    return await readiness_result(db)


@app.get("/metrics", include_in_schema=False)
async def prometheus_metrics(request: Request):
    """Expose local process metrics only when enabled and the peer is allowlisted."""
    return await metrics_response(request)
