from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from app.core.config import settings
from app.core.redis import redis_manager
from app.database import get_db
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
    # Startup: Initialize Redis and background listener
    logger.info("Starting up SQMS application: initializing Redis connectivity...")
    try:
        await redis_manager.init()
    except Exception as exc:
        logger.warning("Redis initialization encountered an error (continuing startup with local fallback): %s", exc)

    yield

    # Shutdown: Cleanly close Redis connections and background tasks
    logger.info("Shutting down SQMS application: closing Redis connections...")
    try:
        await redis_manager.close()
    except Exception as exc:
        logger.warning("Error during Redis shutdown: %s", exc)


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
    try:
        result = await db.execute(text("SELECT 1"))
        if result.scalar() != 1:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database service unavailable",
            )
        return {"status": "healthy", "database": "connected"}
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Database health check failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service unavailable",
        )


@app.get("/health/ready", tags=["Health"], summary="Dependency readiness check")
async def readiness_check(db: AsyncSession = Depends(get_db)):
    """Checks PostgreSQL and, in production, the required Redis dependency."""
    try:
        await db.execute(text("SELECT 1"))
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service unavailable",
        ) from None

    redis_state = "connected" if redis_manager.is_connected else "degraded"
    if settings.ENVIRONMENT.lower() in ("production", "prod"):
        client = redis_manager.client
        try:
            if client is None or not await client.ping():
                raise RuntimeError("Redis did not respond to PING")
            redis_state = "connected"
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Redis service unavailable",
            ) from None
    return {"status": "ready", "database": "connected", "redis": redis_state}
