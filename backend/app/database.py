from collections.abc import AsyncGenerator
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError
from app.core.config import settings
from app.core.database_config import build_async_database_config
from app.models.base import Base
from app.observability.database import instrument_engine
from app.observability.metrics import DB_POOL_TIMEOUTS, set_metrics_collection_enabled

POOL_SIZE = 5
MAX_OVERFLOW = 10

set_metrics_collection_enabled(settings.METRICS_COLLECTION_ENABLED)

# Configure async engine with connection pooling suitable for development
database_config = build_async_database_config(settings.DATABASE_URL)
engine = create_async_engine(
    database_config.url,
    echo=settings.DEBUG,
    connect_args=database_config.connect_args,
    pool_size=POOL_SIZE,  # Maintain 5 active connections in the pool
    max_overflow=MAX_OVERFLOW,  # Allow up to 10 additional burst connections
    pool_timeout=30,      # Seconds to wait before timing out on pool checkout
    pool_recycle=1800,    # Recycle connections after 30 minutes to prevent stale sockets
    pool_pre_ping=True,   # Verify connection health before issuing from the pool
)
instrument_engine(engine, pool_size=POOL_SIZE, max_overflow=MAX_OVERFLOW)

# Asynchronous session factory
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)





async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency that provides an asynchronous database session.
    Manages session lifecycle: yields session, rolls back on exception,
    and ensures the session is closed when the request is completed.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except SQLAlchemyTimeoutError as exc:
            DB_POOL_TIMEOUTS.inc()
            import logging

            logging.getLogger(__name__).error("Database connection pool checkout timed out", extra={"exception_type": type(exc).__name__})
            await session.rollback()
            raise
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

