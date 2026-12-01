"""Staff assignment business logic and database service layer."""

import logging
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.canteen import Counter
from app.models.audit import AuditLog
from app.models.enums import StaffRole, UserRole
from app.models.user import CanteenStaff, User
from app.core.redis import redis_manager
from app.schemas.staff import StaffAssignmentCreate, StaffAssignmentUpdate

logger = logging.getLogger(__name__)


def _assignment_audit(actor: User, assignment: CanteenStaff, action: str, old_scope: dict | None = None) -> AuditLog:
    details = {
        "canteen_id": assignment.canteen_id,
        "user_id": assignment.user_id,
        "counter_id": assignment.counter_id,
        "staff_role": assignment.staff_role.value,
        "is_active": assignment.is_active,
    }
    if old_scope is not None:
        details = {"old": old_scope, "new": details}
    return AuditLog(
        actor_user_id=actor.id,
        actor_label=f"user:{actor.id}",
        action=action,
        target_type="canteen_staff_assignment",
        target_id=str(assignment.id),
        outcome="success",
        details=details,
    )


class StaffAssignmentAlreadyExistsError(Exception):
    """Raised when an attempt is made to create a duplicate staff assignment."""
    pass


class StaffAssignmentNotFoundError(Exception):
    """Raised when a staff assignment is not found in the specified canteen."""
    pass


class UnauthorizedRoleAssignmentError(Exception):
    """Raised when a non-superadmin attempts to assign or promote a user to MANAGER."""
    pass


class InvalidStaffAssignmentError(Exception):
    """Raised when an assignment target user or counter is invalid."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


async def create_staff_assignment(
    db: AsyncSession,
    canteen_id: int,
    staff_in: StaffAssignmentCreate,
    actor: User,
) -> CanteenStaff:
    """
    Creates or reactivates a staff assignment for an eligible user.
    Enforces MANAGER role privilege, target user eligibility, and counter ownership.
    """
    # 1. Enforce that only SUPER_ADMIN can assign MANAGER role
    if staff_in.staff_role == StaffRole.MANAGER and actor.role != UserRole.SUPER_ADMIN:
        raise UnauthorizedRoleAssignmentError("Only SUPER_ADMIN can create or assign a MANAGER role.")

    # 2. Validate target user
    user_stmt = (
        select(User)
        .where(User.id == staff_in.user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    target_user = (await db.execute(user_stmt)).scalar_one_or_none()
    if target_user is None:
        raise InvalidStaffAssignmentError(f"User with ID {staff_in.user_id} not found.", status_code=404)

    if not target_user.is_active:
        raise InvalidStaffAssignmentError("Inactive users cannot be assigned to canteen staff.", status_code=400)

    if target_user.role == UserRole.SUPER_ADMIN:
        raise InvalidStaffAssignmentError("SUPER_ADMIN accounts cannot be assigned as canteen staff.", status_code=400)

    if target_user.role == UserRole.CUSTOMER:
        raise InvalidStaffAssignmentError(
            "CUSTOMER accounts are not eligible for staff assignments. User must have STAFF or CANTEEN_ADMIN role.",
            status_code=400,
        )

    # 3. Validate counter if specified
    if staff_in.counter_id is not None:
        counter_stmt = select(Counter).where(Counter.id == staff_in.counter_id, Counter.canteen_id == canteen_id)
        counter = (await db.execute(counter_stmt)).scalar_one_or_none()
        if counter is None:
            raise InvalidStaffAssignmentError(
                f"Counter with ID {staff_in.counter_id} does not belong to canteen {canteen_id}.",
                status_code=400,
            )

    # 4. Check for existing assignment matching partial unique index constraints
    if staff_in.counter_id is None:
        dup_stmt = select(CanteenStaff).where(
            CanteenStaff.user_id == staff_in.user_id,
            CanteenStaff.canteen_id == canteen_id,
            CanteenStaff.counter_id.is_(None),
        )
    else:
        dup_stmt = select(CanteenStaff).where(
            CanteenStaff.user_id == staff_in.user_id,
            CanteenStaff.canteen_id == canteen_id,
            CanteenStaff.counter_id == staff_in.counter_id,
        )

    existing = (await db.execute(dup_stmt)).scalar_one_or_none()
    if existing is not None:
        if existing.is_active:
            raise StaffAssignmentAlreadyExistsError(
                "An active staff assignment already exists for this configuration."
            )
        # Reactivate existing soft-deactivated row
        if existing.staff_role == StaffRole.MANAGER and actor.role != UserRole.SUPER_ADMIN:
            raise UnauthorizedRoleAssignmentError(
                "Only SUPER_ADMIN can reactivate or modify an existing MANAGER assignment."
            )
        old_scope = {
            "canteen_id": existing.canteen_id,
            "user_id": existing.user_id,
            "counter_id": existing.counter_id,
            "staff_role": existing.staff_role.value,
            "is_active": existing.is_active,
        }
        existing.is_active = True
        existing.staff_role = staff_in.staff_role
        try:
            db.add(_assignment_audit(actor, existing, "assignment.reactivated", old_scope))
            await db.commit()
            await db.refresh(existing)
            return existing
        except Exception as exc:
            await db.rollback()
            logger.error("Failed to reactivate staff assignment: %s", exc)
            raise

    # 5. Insert new assignment
    assignment = CanteenStaff(
        user_id=staff_in.user_id,
        canteen_id=canteen_id,
        counter_id=staff_in.counter_id,
        staff_role=staff_in.staff_role,
        is_active=True,
    )
    db.add(assignment)

    try:
        await db.flush()
        db.add(_assignment_audit(actor, assignment, "assignment.created"))
        await db.commit()
        await db.refresh(assignment)
        return assignment
    except IntegrityError:
        await db.rollback()
        raise StaffAssignmentAlreadyExistsError(
            "A staff assignment with this configuration already exists."
        ) from None
    except Exception as exc:
        await db.rollback()
        logger.error("Unexpected error creating staff assignment: %s", exc)
        raise


async def lookup_staff_candidate(
    db: AsyncSession,
    email: str,
) -> User | None:
    """
    Looks up an eligible staff candidate account by exact email.
    Candidate must be active and possess global role STAFF or CANTEEN_ADMIN.
    CUSTOMERS, SUPER_ADMINS, and inactive users are strictly excluded.
    """
    cleaned_email = email.strip().lower()
    if not cleaned_email or "@" not in cleaned_email:
        return None

    stmt = select(User).where(
        func.lower(User.email) == cleaned_email,
        User.is_active.is_(True),
        User.role.in_([UserRole.STAFF, UserRole.CANTEEN_ADMIN]),
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def get_staff_assignment(
    db: AsyncSession,
    canteen_id: int,
    assignment_id: int,
) -> CanteenStaff | None:
    """Fetches a staff assignment strictly scoped to the specified canteen."""
    stmt = (
        select(CanteenStaff)
        .options(selectinload(CanteenStaff.user), selectinload(CanteenStaff.counter))
        .where(
            CanteenStaff.id == assignment_id,
            CanteenStaff.canteen_id == canteen_id,
        )
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def list_staff_assignments(
    db: AsyncSession,
    canteen_id: int,
    page: int = 1,
    size: int = 20,
) -> tuple[list[CanteenStaff], int]:
    """Retrieves paginated staff assignments with user and counter relations for a canteen."""
    base_query = (
        select(CanteenStaff)
        .options(selectinload(CanteenStaff.user), selectinload(CanteenStaff.counter))
        .where(CanteenStaff.canteen_id == canteen_id)
    )

    count_stmt = select(func.count(CanteenStaff.id)).where(CanteenStaff.canteen_id == canteen_id)
    total_result = await db.execute(count_stmt)
    total = total_result.scalar() or 0

    offset = (page - 1) * size
    stmt = base_query.order_by(CanteenStaff.id).offset(offset).limit(size)
    items = list((await db.execute(stmt)).scalars().all())

    return items, total


async def update_staff_assignment(
    db: AsyncSession,
    assignment: CanteenStaff,
    staff_in: StaffAssignmentUpdate,
    actor: User,
) -> CanteenStaff:
    """
    Updates mutable fields of a staff assignment.
    Validates MANAGER promotion, counter ownership, and uniqueness boundaries.
    """
    original_scope = (assignment.canteen_id, assignment.counter_id, assignment.staff_role, assignment.is_active)
    affected_user_id = assignment.user_id

    # 1. Enforce that existing MANAGER assignments can ONLY be modified by SUPER_ADMIN
    if assignment.staff_role == StaffRole.MANAGER and actor.role != UserRole.SUPER_ADMIN:
        raise UnauthorizedRoleAssignmentError(
            "Only SUPER_ADMIN can modify, reassign, or deactivate an existing MANAGER assignment."
        )

    # 2. Enforce that only SUPER_ADMIN can promote to MANAGER role
    if staff_in.staff_role == StaffRole.MANAGER and actor.role != UserRole.SUPER_ADMIN:
        raise UnauthorizedRoleAssignmentError("Only SUPER_ADMIN can promote or assign to MANAGER role.")

    # 2. Check counter_id if explicitly updated
    if "counter_id" in staff_in.model_fields_set:
        new_counter_id = staff_in.counter_id
        if new_counter_id is not None:
            counter_stmt = select(Counter).where(
                Counter.id == new_counter_id,
                Counter.canteen_id == assignment.canteen_id,
            )
            counter = (await db.execute(counter_stmt)).scalar_one_or_none()
            if counter is None:
                raise InvalidStaffAssignmentError(
                    f"Counter with ID {new_counter_id} does not belong to canteen {assignment.canteen_id}.",
                    status_code=400,
                )

        if new_counter_id != assignment.counter_id:
            # Check for conflict with another assignment
            if new_counter_id is None:
                dup_stmt = select(CanteenStaff).where(
                    CanteenStaff.user_id == assignment.user_id,
                    CanteenStaff.canteen_id == assignment.canteen_id,
                    CanteenStaff.counter_id.is_(None),
                    CanteenStaff.id != assignment.id,
                )
            else:
                dup_stmt = select(CanteenStaff).where(
                    CanteenStaff.user_id == assignment.user_id,
                    CanteenStaff.canteen_id == assignment.canteen_id,
                    CanteenStaff.counter_id == new_counter_id,
                    CanteenStaff.id != assignment.id,
                )
            dup = (await db.execute(dup_stmt)).scalar_one_or_none()
            if dup is not None:
                raise StaffAssignmentAlreadyExistsError(
                    "A staff assignment for this counter configuration already exists."
                )
            assignment.counter_id = new_counter_id

    # 3. Update staff_role if provided
    if staff_in.staff_role is not None:
        assignment.staff_role = staff_in.staff_role

    # 4. Update is_active if provided (soft-deactivation)
    if staff_in.is_active is not None:
        assignment.is_active = staff_in.is_active

    try:
        new_scope = (assignment.canteen_id, assignment.counter_id, assignment.staff_role, assignment.is_active)
        if new_scope != original_scope:
            db.add(
                _assignment_audit(
                    actor,
                    assignment,
                    "assignment.updated",
                    {
                        "canteen_id": original_scope[0],
                        "counter_id": original_scope[1],
                        "staff_role": original_scope[2].value,
                        "is_active": original_scope[3],
                    },
                )
            )
        await db.commit()
        await db.refresh(assignment)
        new_scope = (assignment.canteen_id, assignment.counter_id, assignment.staff_role, assignment.is_active)
        if new_scope != original_scope:
            # The database change is authoritative and committed before invalidation.
            # Receivers also recheck scope for every staff event to close publication races.
            await redis_manager.publish_event(
                event_type="assignment.revoked",
                recipient_user_ids=[affected_user_id],
                payload={"type": "assignment.revoked", "data": {"user_id": affected_user_id}},
            )
        return assignment
    except IntegrityError:
        await db.rollback()
        raise StaffAssignmentAlreadyExistsError(
            "A staff assignment with this configuration already exists."
        ) from None
    except Exception as exc:
        await db.rollback()
        logger.error("Unexpected error updating staff assignment ID %s: %s", assignment.id, exc)
        raise
