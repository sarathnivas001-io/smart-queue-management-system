"""Fail-closed safeguards for explicitly authorized Neon initialization.

This module never reads dotenv files and never emits a connection URL. The
operator supplies target identity separately from DATABASE_URL; the Neon
console is the authority for the endpoint-to-branch mapping.
"""

from __future__ import annotations

import ipaddress
import os
import re
import ssl
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.database_config import build_async_database_config


class CloudInitializationError(RuntimeError):
    """A safe-to-display initialization preflight or guard failure."""


@dataclass(frozen=True)
class ExpectedCloudTarget:
    neon_host: str
    neon_branch_id: str
    database: str
    database_user: str
    alembic_revision: str


@dataclass(frozen=True)
class VerifiedCloudTarget:
    neon_host: str
    neon_branch_id: str
    database: str
    database_user: str
    alembic_revision: str
    server_address: str
    server_port: int
    server_version: str
    tls_version: str


_BRANCH_ID = re.compile(r"br-[a-z0-9-]{6,120}\Z")
_DATABASE_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_$-]{0,62}\Z")


def require_cloud_initialization_opt_in(env: Mapping[str, str] | None = None) -> None:
    values = os.environ if env is None else env
    if values.get("SQMS_ALLOW_CLOUD_INITIALIZATION", "").lower() != "true":
        raise CloudInitializationError(
            "Cloud initialization is disabled; set SQMS_ALLOW_CLOUD_INITIALIZATION=true for this operator action."
        )


def require_customer_promotion_allowed(*, cloud_mode: bool, existing_role: str | None) -> None:
    """Never turn an existing cloud Customer into the privileged owner."""
    if cloud_mode and existing_role == "CUSTOMER":
        raise CloudInitializationError(
            "Cloud bootstrap cannot promote an existing Customer account to Super Admin."
        )


def expected_cloud_target_from_environment(
    env: Mapping[str, str] | None = None,
) -> ExpectedCloudTarget:
    values = os.environ if env is None else env
    required = {
        "SQMS_EXPECTED_NEON_HOST": "Neon endpoint host",
        "SQMS_EXPECTED_NEON_BRANCH_ID": "Neon branch ID",
        "SQMS_EXPECTED_DATABASE": "database name",
        "SQMS_EXPECTED_DATABASE_USER": "database user",
        "SQMS_EXPECTED_ALEMBIC_REVISION": "expected Alembic revision",
    }
    missing = [label for key, label in required.items() if not values.get(key, "").strip()]
    if missing:
        raise CloudInitializationError("Cloud target identity is incomplete: " + ", ".join(missing) + ".")
    return ExpectedCloudTarget(
        neon_host=values["SQMS_EXPECTED_NEON_HOST"].strip().lower(),
        neon_branch_id=values["SQMS_EXPECTED_NEON_BRANCH_ID"].strip(),
        database=values["SQMS_EXPECTED_DATABASE"].strip(),
        database_user=values["SQMS_EXPECTED_DATABASE_USER"].strip(),
        alembic_revision=values["SQMS_EXPECTED_ALEMBIC_REVISION"].strip(),
    )


def repository_alembic_heads(repository_root: Path) -> list[str]:
    config_path = repository_root / "backend" / "alembic.ini"
    if not config_path.is_file():
        raise CloudInitializationError("Repository Alembic configuration was not found.")
    try:
        config = Config(str(config_path))
        config.set_main_option("script_location", str(repository_root / "backend" / "alembic"))
        heads = ScriptDirectory.from_config(config).get_heads()
    except Exception:
        raise CloudInitializationError("Repository Alembic heads could not be verified.") from None
    if len(heads) != 1:
        raise CloudInitializationError("Cloud initialization requires exactly one repository Alembic head.")
    return heads


def validate_static_cloud_target(
    database_url: str,
    expected: ExpectedCloudTarget,
    repository_heads: list[str],
) -> None:
    """Validate separately supplied target identity before opening a socket."""
    if not database_url:
        raise CloudInitializationError("DATABASE_URL must be explicitly supplied in the process environment.")
    if not _BRANCH_ID.fullmatch(expected.neon_branch_id):
        raise CloudInitializationError("Expected Neon branch ID is malformed.")
    if not _DATABASE_IDENTIFIER.fullmatch(expected.database):
        raise CloudInitializationError("Expected database identity is malformed.")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,62}", expected.database_user):
        raise CloudInitializationError("Expected database user identity is malformed.")
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,150}", expected.alembic_revision):
        raise CloudInitializationError("Expected Alembic revision is malformed.")
    if len(repository_heads) != 1 or expected.alembic_revision != repository_heads[0]:
        raise CloudInitializationError("Expected Alembic revision does not match the repository head; no migration was run.")

    try:
        url = make_url(database_url)
    except Exception:
        raise CloudInitializationError("DATABASE_URL is malformed.") from None
    host = (url.host or "").lower().rstrip(".")
    expected_host = expected.neon_host.lower().rstrip(".")
    try:
        ipaddress.ip_address(host)
        is_ip_literal = True
    except ValueError:
        is_ip_literal = False
    if (
        url.drivername not in {"postgresql", "postgresql+asyncpg"}
        or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+neon\.tech", host)
        or not host.endswith(".neon.tech")
        or host in {"localhost", "localhost.localdomain"}
        or is_ip_literal
        or host != expected_host
        or url.port not in (None, 5432)
    ):
        raise CloudInitializationError("DATABASE_URL endpoint does not match the independently supplied Neon endpoint.")
    if host.split(".", 1)[0].endswith("-pooler"):
        raise CloudInitializationError("Cloud initialization requires the verified direct Neon endpoint, not a pooler endpoint.")
    if (url.database or "") in {"sqms_local", "postgres", "template0", "template1"}:
        raise CloudInitializationError("DATABASE_URL targets a protected or administrative database.")
    if (url.database or "").startswith("sqms_test_"):
        raise CloudInitializationError("DATABASE_URL targets a disposable test database, not the confirmed cloud database.")
    if url.database != expected.database:
        raise CloudInitializationError("DATABASE_URL database name does not match the independently supplied identity.")
    if url.username != expected.database_user:
        raise CloudInitializationError("DATABASE_URL role does not match the independently supplied database user.")

    try:
        config = build_async_database_config(url)
    except Exception:
        raise CloudInitializationError("DATABASE_URL does not satisfy the supported asyncpg/TLS configuration.") from None
    tls_context = config.connect_args.get("ssl")
    if not isinstance(tls_context, ssl.SSLContext) or tls_context.verify_mode != ssl.CERT_REQUIRED or not tls_context.check_hostname:
        raise CloudInitializationError("Neon initialization requires strict TLS certificate and hostname verification.")


async def verify_cloud_database_target(
    engine: AsyncEngine,
    database_url: str,
    expected: ExpectedCloudTarget,
    repository_heads: list[str],
    *,
    confirmed_branch_id: str,
    connect_args: Mapping[str, Any],
) -> VerifiedCloudTarget:
    """Read-only server identity, TLS, and migration check for cloud commands."""
    validate_static_cloud_target(database_url, expected, repository_heads)
    if confirmed_branch_id != expected.neon_branch_id:
        raise CloudInitializationError("Typed Neon branch confirmation did not match the expected branch ID.")
    expected_url = make_url(database_url)
    engine_url = engine.url
    engine_tls = connect_args.get("ssl")
    if (
        engine_url.host != expected_url.host
        or engine_url.database != expected_url.database
        or engine_url.username != expected_url.username
        or (engine_url.port or 5432) != (expected_url.port or 5432)
        or engine_url.drivername != "postgresql+asyncpg"
        or not isinstance(engine_tls, ssl.SSLContext)
        or engine_tls.verify_mode != ssl.CERT_REQUIRED
        or not engine_tls.check_hostname
    ):
        raise CloudInitializationError("Database engine does not match the independently verified target and strict TLS configuration.")
    try:
        async with engine.connect() as connection:
            result = await connection.execute(text(
                "SELECT current_database(), current_user, inet_server_addr()::text, "
                "inet_server_port(), current_setting('server_version')"
            ))
            database, database_user, address, port, version = result.one()
            tls_result = await connection.execute(text(
                "SELECT ssl, version FROM pg_stat_ssl WHERE pid = pg_backend_pid()"
            ))
            tls_row = tls_result.one_or_none()
            migration_result = await connection.execute(text("SELECT version_num FROM alembic_version"))
            revisions = [row[0] for row in migration_result.fetchall()]
    except Exception:
        raise CloudInitializationError(
            "Read-only cloud target verification failed; credentials and connection details were suppressed."
        ) from None

    if database != expected.database or database_user != expected.database_user:
        raise CloudInitializationError("Connected database identity does not match the expected target.")
    if len(revisions) != 1 or revisions[0] != repository_heads[0]:
        raise CloudInitializationError("Connected database migration revision does not match repository head; no migration was run.")
    if tls_row is None:
        raise CloudInitializationError("Connected database did not expose its current-session TLS status.")
    # Neon may report pg_stat_ssl.ssl=false even when the client negotiated TLS
    # through its proxy. The mandatory client SSLContext remains the security
    # control; preserve the server-view discrepancy as evidence, not a false
    # claim that the client connected without TLS.
    tls_version = str(tls_row[1]) if tls_row[0] and tls_row[1] else "server-view-unreported; client strict TLS verification active"
    return VerifiedCloudTarget(
        neon_host=expected.neon_host,
        neon_branch_id=expected.neon_branch_id,
        database=database,
        database_user=database_user,
        alembic_revision=revisions[0],
        server_address=str(address or "unknown"),
        server_port=int(port or 0),
        server_version=str(version),
        tls_version=tls_version,
    )
