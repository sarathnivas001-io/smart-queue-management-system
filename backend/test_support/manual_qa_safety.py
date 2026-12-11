"""Fail-closed target validation for temporary manual-QA tooling."""

from __future__ import annotations

import re

from sqlalchemy.engine import URL, make_url


PROTECTED_DATABASES = {
    "sqms_local",
    "sqms_db",
    "sqms_test_qa_20261201",
    "sqms_test_stage12_1_20261203_f84b",
}
PROTECTED_PREFIXES = (
    "sqms_test_qa_",
    "sqms_test_stage12_1_",
    "sqms_test_stage114_",
    "sqms_test_codex_",
    "sqms_test_perf_",
    "sqms_test_stage12_2_",
)
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
_SAFE_DATABASE_NAME = re.compile(r"^sqms_test_[a-z0-9_]{8,60}$")


def resolve_manual_qa_database_url(source: str | URL, target_database: str | None) -> URL:
    """Require an explicit, unprotected disposable target and local PostgreSQL."""
    if not target_database or target_database != target_database.strip():
        raise ValueError("An explicit SQMS_MANUAL_QA_DATABASE is required.")
    if not _SAFE_DATABASE_NAME.fullmatch(target_database):
        raise ValueError("Manual QA database must be a valid sqms_test_* database name.")
    if target_database in PROTECTED_DATABASES or target_database.startswith(PROTECTED_PREFIXES):
        raise ValueError("Manual QA database target is protected.")

    parsed = make_url(source) if isinstance(source, str) else source
    if parsed.host not in LOOPBACK_HOSTS:
        raise ValueError("Manual QA PostgreSQL must use a loopback host.")
    effective = parsed.set(database=target_database)
    if effective.database != target_database or effective.host not in LOOPBACK_HOSTS:
        raise ValueError("Effective manual QA database target could not be verified.")
    return effective


def verify_manual_qa_database(actual_database: str | None, target_database: str) -> None:
    """Refuse any mutation unless the active connection matches the authorized target."""
    if actual_database != target_database:
        raise RuntimeError("Connected database does not match the authorized manual QA target.")
    if target_database in PROTECTED_DATABASES or target_database.startswith(PROTECTED_PREFIXES):
        raise RuntimeError("Connected database is protected; refusing mutation.")


def validate_manual_qa_redis_url(value: str | None) -> URL:
    """Require explicit credential-free loopback Redis on a non-default logical DB."""
    if not value:
        raise ValueError("An explicit SQMS_MANUAL_QA_REDIS_URL is required.")
    parsed = make_url(value)
    if (
        parsed.drivername not in {"redis", "rediss"}
        or parsed.host not in LOOPBACK_HOSTS
        or not parsed.database
        or int(parsed.database) == 0
        or parsed.username
        or parsed.password
    ):
        raise ValueError("Manual QA Redis must be credential-free loopback Redis on a logical DB above 0.")
    return parsed
