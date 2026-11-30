from collections.abc import AsyncGenerator
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from app.core.config import settings
from app.models.base import Base

# Configure async engine with connection pooling suitable for development
engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.DEBUG,
    pool_size=5,          # Maintain 5 active connections in the pool
    max_overflow=10,      # Allow up to 10 additional burst connections
    pool_timeout=30,      # Seconds to wait before timing out on pool checkout
    pool_recycle=1800,    # Recycle connections after 30 minutes to prevent stale sockets
    pool_pre_ping=True,   # Verify connection health before issuing from the pool
)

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
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()

