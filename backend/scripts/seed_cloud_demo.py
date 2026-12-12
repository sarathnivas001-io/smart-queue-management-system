"""Initialize synthetic SQMS portfolio data in a verified Neon database.

Cloud-only operator utility. It never loads dotenv files, runs migrations,
connects to Redis, or performs automatic cleanup.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.cloud_demo_seed import (  # noqa: E402
    DemoSeedError,
    expected_new_account_password_labels,
    initialize_demo_dataset,
    inspect_demo_initialization,
    resolve_private_manifest_path,
    sanitized_summary,
    validate_password_pair,
)
from app.core.cloud_initialization import (  # noqa: E402
    CloudInitializationError,
    ExpectedCloudTarget,
    expected_cloud_target_from_environment,
    repository_alembic_heads,
    require_cloud_initialization_opt_in,
    validate_static_cloud_target,
    verify_cloud_database_target,
)
from app.core.database_config import build_async_database_config  # noqa: E402


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Safely inspect or initialize synthetic SQMS cloud demo data.")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--preflight", action="store_true", help="Verify target, TLS, and migration state only.")
    modes.add_argument("--dry-run", action="store_true", help="Read-only check for ownership and seed conflicts.")
    modes.add_argument("--execute", action="store_true", help="Create the synthetic dataset after explicit confirmation.")
    parser.add_argument("--manifest", help="Absolute private manifest path outside the repository.")
    parser.add_argument("--owner-super-admin-id", type=int, help="Existing active Super Admin primary key.")
    parser.add_argument("--preserve-customer-id", type=int, help="Existing hosted integration Customer primary key.")
    return parser.parse_args()


def _require_execution_opt_in() -> None:
    if os.environ.get("SQMS_ALLOW_CLOUD_DEMO_SEED", "").lower() != "true":
        raise DemoSeedError("Execution is disabled; set SQMS_ALLOW_CLOUD_DEMO_SEED=true for this operator action.")


def _confirm_expected_branch(target: ExpectedCloudTarget) -> str:
    print("The Neon Console is the authority for endpoint-to-branch mapping.")
    print(f"Expected endpoint: {target.neon_host}")
    print(f"Expected branch ID: {target.neon_branch_id}")
    supplied = input("Type the exact branch ID shown beside this endpoint in Neon Console: ").strip()
    if supplied != target.neon_branch_id:
        raise CloudInitializationError("Neon branch confirmation did not match; no initialization was performed.")
    return supplied


def _collect_password_hashes() -> dict[str, str]:
    # Import the exact existing Argon2 helper only after target checks and the
    # explicit destructive-scope confirmation have succeeded.
    from app.core.security import get_password_hash_sync

    hashes: dict[str, str] = {}
    for key, email in expected_new_account_password_labels():
        while True:
            password = getpass.getpass(f"Password for {email} (12+ characters): ")
            confirmation = getpass.getpass(f"Confirm password for {email}: ")
            try:
                validate_password_pair(password, confirmation)
                break
            except DemoSeedError as exc:
                print(str(exc))
        hashes[key] = get_password_hash_sync(password)
        del password, confirmation
    return hashes


async def _run(args: argparse.Namespace) -> int:
    require_cloud_initialization_opt_in()
    database_url = os.environ.get("DATABASE_URL", "")
    if not database_url:
        raise CloudInitializationError("DATABASE_URL must be supplied explicitly in the process environment.")
    target = expected_cloud_target_from_environment()
    repository_root = Path(__file__).resolve().parents[2]
    heads = repository_alembic_heads(repository_root)
    validate_static_cloud_target(database_url, target, heads)

    if args.execute:
        _require_execution_opt_in()
        if not args.manifest or args.owner_super_admin_id is None or args.preserve_customer_id is None:
            raise DemoSeedError("Execution requires --manifest, --owner-super-admin-id, and --preserve-customer-id.")
    elif args.dry_run:
        if not args.manifest or args.owner_super_admin_id is None or args.preserve_customer_id is None:
            raise DemoSeedError("Dry-run requires --manifest, --owner-super-admin-id, and --preserve-customer-id.")

    manifest_path = None
    if args.manifest:
        manifest_path = resolve_private_manifest_path(args.manifest, repository_root)

    config = build_async_database_config(database_url)
    engine = create_async_engine(
        config.url,
        connect_args=config.connect_args,
        pool_pre_ping=True,
        pool_size=1,
        max_overflow=0,
        echo=False,
    )
    sessions: async_sessionmaker[AsyncSession] = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    try:
        confirmed_branch_id = _confirm_expected_branch(target)
        verified = await verify_cloud_database_target(
            engine,
            database_url,
            target,
            heads,
            confirmed_branch_id=confirmed_branch_id,
            connect_args=config.connect_args,
        )

        if args.preflight:
            print(
                "Read-only cloud preflight passed: "
                f"{verified.neon_host}/{verified.database} as {verified.database_user}; "
                f"Alembic {verified.alembic_revision}; TLS {verified.tls_version}."
            )
            print("No database writes, migrations, or Redis operations were performed.")
            return 0

        if verified.neon_branch_id != target.neon_branch_id:
            raise CloudInitializationError("Verified Neon branch identity changed; operation stopped.")

        result = await inspect_demo_initialization(
            sessions,
            manifest_path=manifest_path,
            target=target,
            owner_super_admin_id=args.owner_super_admin_id,
            preserved_customer_id=args.preserve_customer_id,
        )
        if args.dry_run:
            print("Read-only demo dry-run passed. Planned record counts:")
            for label, count in result.get("counts", {}).items():
                print(f"  {label}: {count}")
            if result.get("already_initialized"):
                print("A matching committed manifest exists; rerun will leave all rows and session state unchanged.")
            print("No database writes or manifest changes were performed.")
            return 0

        if result.get("already_initialized") or result.get("reconcile_committed_manifest"):
            outcome = await initialize_demo_dataset(
                sessions,
                manifest_path=manifest_path,
                target=target,
                owner_super_admin_id=args.owner_super_admin_id,
                preserved_customer_id=args.preserve_customer_id,
                password_hashes={},
            )
            print(sanitized_summary(outcome))
            return 0

        print("This creates only the fixed synthetic SQMS demo dataset and does not delete or alter existing records.")
        if input("Type INITIALIZE SQMS DEMO DATA to continue: ").strip() != "INITIALIZE SQMS DEMO DATA":
            print("Initialization cancelled; no database rows were written.")
            return 1
        password_hashes = _collect_password_hashes()
        # Re-verify the connected server immediately before the only write path.
        await verify_cloud_database_target(
            engine,
            database_url,
            target,
            heads,
            confirmed_branch_id=confirmed_branch_id,
            connect_args=config.connect_args,
        )
        outcome = await initialize_demo_dataset(
            sessions,
            manifest_path=manifest_path,
            target=target,
            owner_super_admin_id=args.owner_super_admin_id,
            preserved_customer_id=args.preserve_customer_id,
            password_hashes=password_hashes,
        )
        print(sanitized_summary(outcome))
        print("The private manifest stores target identity and owned record IDs only; it contains no passwords or hashes.")
        print("Distribute credentials only through a private owner-managed channel.")
        return 0
    finally:
        await engine.dispose()


def main() -> int:
    args = _parse_args()
    try:
        return asyncio.run(_run(args))
    except (CloudInitializationError, DemoSeedError) as exc:
        print(str(exc))
        return 2
    except Exception as exc:
        # Do not display driver exceptions: they may contain endpoint details.
        print(f"Cloud demo operation stopped safely ({type(exc).__name__}); inspect local secure logs without sharing secrets.")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
