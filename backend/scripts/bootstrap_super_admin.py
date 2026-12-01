"""One-time, operator-run bootstrap for the first active Super Admin.

Set SQMS_ALLOW_SUPER_ADMIN_BOOTSTRAP=true explicitly before invoking. Passwords
are entered interactively and are never accepted as command-line arguments.
"""
import asyncio
import getpass
import os
import re
import sys
from pathlib import Path

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.security import get_password_hash
from app.database import AsyncSessionLocal, engine
from app.models.audit import AuditLog
from app.models.enums import UserRole
from app.models.user import User
from app.services.super_admin_governance import (
    active_super_admin_count,
    lock_super_admin_governance,
)


async def bootstrap() -> int:
    if os.environ.get("SQMS_ALLOW_SUPER_ADMIN_BOOTSTRAP", "").lower() != "true":
        print("Bootstrap is disabled. Set SQMS_ALLOW_SUPER_ADMIN_BOOTSTRAP=true for this one-time operator action.")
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


async def main() -> int:
    try:
        return await bootstrap()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
