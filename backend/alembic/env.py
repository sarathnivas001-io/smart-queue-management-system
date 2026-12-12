import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

# 1. Safely load application settings from app.core.config (never hardcode credentials)
from app.core.config import settings
from app.core.database_config import build_async_database_config

# 2. Import Base and ensure all domain models are loaded so Base.metadata contains all tables
from app.models.base import Base
import app.models  # noqa: F401 - registers User, Canteen, Counter, MenuItem, Order, etc.

# Alembic Config object provides access to alembic.ini values
config = context.config

# Interpret the config file for Python logging
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Share the application's asyncpg URL and TLS normalization. ConfigParser uses
# percent interpolation, so escape URL-encoded credentials while storing the
# value; Alembic reads it back with the original percent escapes.
database_config = build_async_database_config(settings.DATABASE_URL)
config.set_main_option(
    "sqlalchemy.url",
    database_config.url.render_as_string(hide_password=False).replace("%", "%%"),
)

# Target metadata for autogenerate support
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    Configures the context with just a URL and emits SQL DDL to standard output.
    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Callback executed in the sync connection context."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Creates an async engine and executes migrations via connection.run_sync."""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=database_config.connect_args,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode using asyncio."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
