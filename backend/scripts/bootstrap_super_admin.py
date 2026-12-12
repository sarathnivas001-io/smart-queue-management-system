"""One-time, operator-run bootstrap for the first active Super Admin.

Set SQMS_ALLOW_SUPER_ADMIN_BOOTSTRAP=true explicitly before invoking. Passwords
are entered interactively and are never accepted as command-line arguments.
"""
import asyncio
import argparse
import getpass
import os
import re
import sys
from pathlib import Path

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_task_engine = None

async def bootstrap(*, cloud_mode: bool = False) -> int:
    global _task_engine
    if os.environ.get("SQMS_ALLOW_SUPER_ADMIN_BOOTSTRAP", "").lower() != "true":
        print("Bootstrap is disabled. Set SQMS_ALLOW_SUPER_ADMIN_BOOTSTRAP=true for this one-time operator action.")
        return 2

    expected_target = None
    heads = None
    raw_database_url = None
    if cloud_mode:
        from app.core.cloud_initialization import (
            CloudInitializationError,
            expected_cloud_target_from_environment,
            repository_alembic_heads,
            require_cloud_initialization_opt_in,
            require_customer_promotion_allowed,
            verify_cloud_database_target,
        )

        try:
            require_cloud_initialization_opt_in()
            # Do not allow pydantic-settings to fall back to backend/.env for a
            # cloud target. DATABASE_URL must be explicitly process-scoped.
            raw_database_url = os.environ.get("DATABASE_URL", "")
            if not raw_database_url:
                raise CloudInitializationError("Cloud bootstrap requires DATABASE_URL in the process environment.")
            expected_target = expected_cloud_target_from_environment()
            repository_root = Path(__file__).resolve().parents[2]
            heads = repository_alembic_heads(repository_root)
        except CloudInitializationError as exc:
            print(str(exc))
            return 2

    # Delay application imports until the cloud opt-in and explicit target URL
    # checks have passed. The ordinary local invocation remains unchanged.
    from app.core.security import get_password_hash
    from app.database import AsyncSessionLocal, database_config, engine
    _task_engine = engine
    if cloud_mode:
        # The local development settings file may enable SQLAlchemy echo. Never
        # log bind parameters for a cloud bootstrap, especially password hashes.
        engine.echo = False
    from app.models.audit import AuditLog
    from app.models.enums import UserRole
    from app.models.user import User
    from app.services.super_admin_governance import (
        active_super_admin_count,
        lock_super_admin_governance,
    )

    if cloud_mode:
        try:
            from app.core.config import settings
            from app.core.cloud_initialization import CloudInitializationError

            if str(settings.DATABASE_URL) != raw_database_url:
                raise CloudInitializationError("Loaded database target differs from the explicit process URL.")
            print("Cloud bootstrap target preflight (read-only):")
            print(f"  Neon endpoint: {expected_target.neon_host}")
            print(f"  Expected Neon branch: {expected_target.neon_branch_id}")
            print(f"  Database / role: {expected_target.database} / {expected_target.database_user}")
            print(f"  Required Alembic revision: {expected_target.alembic_revision}")
            print("Type the exact Neon branch ID shown in the Neon Console to confirm its endpoint mapping.")
            verified = await verify_cloud_database_target(
                engine,
                raw_database_url,
                expected_target,
                heads,
                confirmed_branch_id=input("Neon branch ID: ").strip(),
                connect_args=database_config.connect_args,
            )
            print(
                "Verified read-only target: "
                f"{verified.neon_host}/{verified.database} as {verified.database_user}; "
                f"revision {verified.alembic_revision}; TLS {verified.tls_version}."
            )
        except CloudInitializationError as exc:
            print(str(exc))
            await engine.dispose()
            return 2

    email = input("Super Admin email: ").strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        print("A valid email address is required.")
        return 2
    full_name = input("Full name (used only if creating a new account): ").strip()

    async with AsyncSessionLocal() as db:
        try:
            await lock_super_admin_governance(db)
            if await active_super_admin_count(db) > 0:
                await db.rollback()
                print("Bootstrap refused: an active Super Admin already exists.")
                return 3

            existing = (
                await db.execute(select(User).where(User.email == email).with_for_update())
            ).scalar_one_or_none()
            if existing is not None and not existing.is_active:
                await db.rollback()
                print("Bootstrap refused: the selected account is inactive. Resolve it through an authorized recovery process.")
                return 3
            if cloud_mode and existing is not None:
                try:
                    require_customer_promotion_allowed(
                        cloud_mode=True,
                        existing_role=existing.role.value,
                    )
                except CloudInitializationError as exc:
                    await db.rollback()
                    print(f"Cloud bootstrap refused: {exc}")
                    return 3

            old_role = existing.role.value if existing is not None else None

            password_hash = None
            if existing is None:
                if not full_name:
                    print("A name is required when creating a new account.")
                    await db.rollback()
                    return 2
                password = getpass.getpass("New account password (12+ characters): ")
                confirmation = getpass.getpass("Confirm password: ")
                if len(password) < 12 or password != confirmation:
                    print("Password confirmation failed or did not meet the 12-character minimum.")
                    await db.rollback()
                    return 2
                password_hash = await get_password_hash(password)

            print("This will grant SUPER_ADMIN to the selected active account.")
            if input("Type GRANT SUPER ADMIN to continue: ").strip() != "GRANT SUPER ADMIN":
                await db.rollback()
                print("Bootstrap cancelled.")
                return 1

            if existing is None:
                existing = User(
                    email=email,
                    full_name=full_name,
                    hashed_password=password_hash,
                    role=UserRole.SUPER_ADMIN,
                    is_active=True,
                )
                db.add(existing)
                await db.flush()
            else:
                existing.role = UserRole.SUPER_ADMIN

            db.add(
                AuditLog(
                    actor_user_id=None,
                    actor_label=f"operator:{getpass.getuser()}",
                    action="super_admin.bootstrap",
                    target_type="user",
                    target_id=str(existing.id),
                    outcome="success",
                    details={
                        "old_role": old_role,
                        "new_role": UserRole.SUPER_ADMIN.value,
                        "account_created": password_hash is not None,
                    },
                )
            )
            await db.commit()
            print(f"Super Admin bootstrap completed for user id {existing.id}.")
            return 0
        except Exception as exc:
            await db.rollback()
            print(f"Bootstrap failed: {type(exc).__name__}")
            return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap the first SQMS Super Admin.")
    parser.add_argument(
        "--cloud",
        action="store_true",
        help="Require explicit cloud target, branch, database, TLS, and migration verification.",
    )
    args = parser.parse_args()

    async def run() -> int:
        try:
            return await bootstrap(cloud_mode=args.cloud)
        finally:
            if _task_engine is not None:
                await _task_engine.dispose()

    return asyncio.run(run())


if __name__ == "__main__":
    sys.exit(main())
