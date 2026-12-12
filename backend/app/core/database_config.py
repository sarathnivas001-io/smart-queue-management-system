"""Build safe SQLAlchemy asyncpg settings from PostgreSQL URLs.

Neon connection strings are commonly published in libpq form. This module
normalizes them for SQLAlchemy's asyncpg dialect and enforces certificate and
hostname verification for Neon hosts. It never loads environment files.
"""

from __future__ import annotations

import ssl
import warnings
from dataclasses import dataclass
from typing import Any

from sqlalchemy.engine import URL, make_url


_SUPPORTED_DRIVERS = {"postgresql", "postgresql+asyncpg"}
_CLOUD_SSL_MODES = {"require", "verify-ca", "verify-full"}
_LOCAL_SSL_MODES = {"disable", "allow", "prefer", "require", "verify-ca", "verify-full"}


@dataclass(frozen=True)
class AsyncDatabaseConfig:
    """Normalized URL and driver connection arguments."""

    url: URL
    connect_args: dict[str, Any]


def build_async_database_config(raw_url: str | URL) -> AsyncDatabaseConfig:
    """Normalize a PostgreSQL URL for asyncpg without weakening cloud TLS.

    Generic ``postgresql://`` URLs are explicitly switched to asyncpg. The
    ``sslmode`` libpq option is translated because asyncpg does not accept that
    keyword. Neon hosts always use Python's default trust store with hostname
    checking, regardless of a weaker ``sslmode=require`` input.
    """
    url = make_url(raw_url) if isinstance(raw_url, str) else raw_url
    if url.drivername not in _SUPPORTED_DRIVERS:
        raise ValueError("DATABASE_URL must use PostgreSQL with the asyncpg driver.")

    is_neon = bool(url.host and url.host.lower().rstrip(".").endswith(".neon.tech"))
    query = dict(url.query)
    lowered_keys = {key.lower(): key for key in query}
    sslmode_key = lowered_keys.get("sslmode")
    channel_binding_key = lowered_keys.get("channel_binding")
    ssl_key = lowered_keys.get("ssl")
    connect_args: dict[str, Any] = {}

    if sslmode_key:
        sslmode = str(query[sslmode_key]).lower()
        allowed_modes = _CLOUD_SSL_MODES if is_neon else _LOCAL_SSL_MODES
        if sslmode not in allowed_modes:
            raise ValueError("DATABASE_URL contains an unsupported or unsafe sslmode.")
        query.pop(sslmode_key)
        if is_neon:
            if sslmode != "verify-full":
                warnings.warn(
                    "Neon sslmode is replaced with strict TLS certificate and hostname verification.",
                    RuntimeWarning,
                    stacklevel=2,
                )
            connect_args["ssl"] = ssl.create_default_context()
        elif sslmode == "disable":
            connect_args["ssl"] = False
        else:
            # asyncpg accepts the libpq mode strings as its `ssl` argument;
            # preserve the requested local mode instead of approximating it.
            connect_args["ssl"] = sslmode
    elif is_neon:
        connect_args["ssl"] = ssl.create_default_context()

    if is_neon and ssl_key:
        # A URL's ssl option can override an SSLContext in asyncpg. Keep strict
        # TLS policy centralized in connect_args instead of accepting it.
        ssl_value = str(query[ssl_key]).lower()
        if ssl_value in {"disable", "false", "0"}:
            raise ValueError("Neon connections cannot disable TLS.")
        query.pop(ssl_key)
        warnings.warn(
            "Neon URL ssl option is replaced with strict TLS certificate and hostname verification.",
            RuntimeWarning,
            stacklevel=2,
        )

    if channel_binding_key:
        query.pop(channel_binding_key)
        warnings.warn(
            "asyncpg does not support the URL channel_binding option; it was removed. TLS verification remains enabled.",
            RuntimeWarning,
            stacklevel=2,
        )

    normalized = url.set(
        drivername="postgresql+asyncpg",
        query=query,
    )
    return AsyncDatabaseConfig(url=normalized, connect_args=connect_args)
