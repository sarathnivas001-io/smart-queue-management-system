"""Create a new, empty, explicitly named performance test database."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import psycopg
from dotenv import dotenv_values
from sqlalchemy.engine import make_url
from psycopg import sql


ROOT = Path(__file__).resolve().parents[2]
BACKEND_ENV = ROOT / "backend" / ".env"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", default="sqms_test_perf_20261202")
    args = parser.parse_args()
    if not args.target.startswith("sqms_test_perf_") or not args.target.replace("_", "").isalnum():
        raise SystemExit("Refusing: target database must use the sqms_test_perf_* naming convention.")

    values = dotenv_values(BACKEND_ENV)
    raw_url = os.environ.get("DATABASE_URL") or values.get("DATABASE_URL")
    if not raw_url:
        raise SystemExit("DATABASE_URL is not configured in the process environment or backend/.env.")
    configured = make_url(raw_url)
    if configured.host not in {"localhost", "127.0.0.1", "::1"}:
        raise SystemExit("Refusing: performance database provisioning is limited to loopback PostgreSQL.")
    maintenance_url = configured.set(drivername="postgresql", database="postgres")
    connection_string = maintenance_url.render_as_string(hide_password=False)

    with psycopg.connect(connection_string, connect_timeout=3, autocommit=True) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT version(), current_user, rolcreatedb FROM pg_roles WHERE rolname = current_user")
            version, _, can_create = cursor.fetchone()
            cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (args.target,))
            if cursor.fetchone():
                raise SystemExit(f"Refusing to reuse existing database '{args.target}'; choose a fresh test name.")
            if not can_create:
                raise SystemExit("The configured local PostgreSQL role cannot create databases.")
            cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(args.target)))

    test_url = configured.set(database=args.target)
    with psycopg.connect(test_url.set(drivername="postgresql").render_as_string(hide_password=False), connect_timeout=3) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database(), version()")
            database, test_version = cursor.fetchone()

    print(f"Created empty test database: {database}")
    print(version.split(",")[0])
    print(test_version.split(",")[0])
    print("The database was created empty; no existing database was read or modified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
