import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.redis import redis_manager
from app.models.audit import AuditLog
from app.models.enums import StaffRole, UserRole
from app.models.user import CanteenStaff, User

logger = logging.getLogger(__name__)
SUPER_ADMIN_GOVERNANCE_LOCK_ID = 1042716


class GlobalUserNotFoundError(Exception):
    pass


class FinalActiveSuperAdminError(Exception):
    pass


async def lock_super_admin_governance(db: AsyncSession) -> None:
    """Serialize all changes that can alter the set of active Super Admins."""
    await db.execute(select(func.pg_advisory_xact_lock(SUPER_ADMIN_GOVERNANCE_LOCK_ID)))


async def active_super_admin_count(db: AsyncSession) -> int:
    result = await db.execute(
        select(func.count(User.id)).where(
            User.role == UserRole.SUPER_ADMIN,
            User.is_active.is_(True),
        )
    )
    return int(result.scalar_one())


async def list_canteen_admin_assignments(
    db: AsyncSession,
    canteen_id: int,
    page: int = 1,
    size: int = 50,
) -> tuple[list[CanteenStaff], int]:
    filters = (
        CanteenStaff.canteen_id == canteen_id,
        CanteenStaff.counter_id.is_(None),
        CanteenStaff.staff_role == StaffRole.MANAGER,
        User.role == UserRole.CANTEEN_ADMIN,
    )
    count_stmt = select(func.count(CanteenStaff.id)).join(User, User.id == CanteenStaff.user_id).where(*filters)
    total = int((await db.execute(count_stmt)).scalar_one())
    stmt = (
        select(CanteenStaff)
        .join(User, User.id == CanteenStaff.user_id)
        .options(selectinload(CanteenStaff.user))
        .where(*filters)
        .order_by(CanteenStaff.id)
        .offset((page - 1) * size)
        .limit(size)
    )
    items = list((await db.execute(stmt)).scalars().all())
    return items, total


async def change_user_role(
    db: AsyncSession,
    actor: User,
    target_user_id: int,
    new_role: UserRole,
) -> User:
    await lock_super_admin_governance(db)

    fresh_actor = (
        await db.execute(
            select(User)
            .where(User.id == actor.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if fresh_actor is None or not fresh_actor.is_active or fresh_actor.role != UserRole.SUPER_ADMIN:
        raise PermissionError("Active Super Admin authorization is required.")

    target = (
        await db.execute(
            select(User)
            .where(User.id == target_user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if target is None:
        raise GlobalUserNotFoundError(f"User {target_user_id} was not found.")

    old_role = target.role
    if old_role == new_role:
        return target
    if target.is_active and old_role == UserRole.SUPER_ADMIN and new_role != UserRole.SUPER_ADMIN:
        if await active_super_admin_count(db) <= 1:
            raise FinalActiveSuperAdminError("The final active Super Admin cannot be demoted.")

    target.role = new_role
    db.add(
        AuditLog(
            actor_user_id=fresh_actor.id,
            actor_label=f"user:{fresh_actor.id}",
            action="user.role_changed",
            target_type="user",
            target_id=str(target.id),
            outcome="success",
            details={"old_role": old_role.value, "new_role": new_role.value},
        )
    )
    try:
        await db.commit()
        await db.refresh(target)
    except Exception:
        await db.rollback()
        raise

    try:
        await redis_manager.publish_event(
            event_type="user.privilege_changed",
            recipient_user_ids=[target.id],
            payload={"type": "user.privilege_changed", "data": {"user_id": target.id}},
        )
    except Exception as exc:
        logger.error(
            "Role change for user_id=%s committed but socket invalidation failed (%s)",
            target.id,
            type(exc).__name__,
        )
    return target
