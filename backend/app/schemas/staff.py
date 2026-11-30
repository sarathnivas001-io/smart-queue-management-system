"""Pydantic schemas for Staff Assignment management."""

from datetime import datetime
from typing import TYPE_CHECKING
from pydantic import BaseModel, ConfigDict, Field
from app.models.enums import StaffRole, UserRole

if TYPE_CHECKING:
    from app.models.user import CanteenStaff


class StaffCandidateResponse(BaseModel):
    """Safe minimal representation of an eligible staff candidate for assignment."""

    user_id: int
    full_name: str
    email: str
    global_role: UserRole

    model_config = ConfigDict(from_attributes=True)


class StaffAssignmentCreate(BaseModel):
    """Schema for assigning an eligible user to canteen staff."""

    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(
        ...,
        description="ID of the eligible user (must be an active user with role STAFF or CANTEEN_ADMIN)",
    )
    counter_id: int | None = Field(
        default=None,
        description="Optional counter ID within this canteen. If omitted/null, represents a canteen-wide assignment.",
    )
    staff_role: StaffRole = Field(
        default=StaffRole.OPERATOR,
        description="Operational staff role (MANAGER, OPERATOR, or CASHIER). Only SUPER_ADMIN can assign MANAGER.",
    )


class StaffAssignmentUpdate(BaseModel):
    """Schema for updating an existing staff assignment."""

    model_config = ConfigDict(extra="forbid")

    counter_id: int | None = Field(
        default=None,
        description="Updated counter ID, or null for canteen-wide scope",
    )
    staff_role: StaffRole | None = Field(
        default=None,
        description="Updated operational role (MANAGER, OPERATOR, or CASHIER)",
    )
    is_active: bool | None = Field(
        default=None,
        description="Active operational status (soft-deactivation)",
    )


class StaffAssignmentResponse(BaseModel):
    """Safe public representation of a staff assignment with identity fields."""

    id: int
    user_id: int
    canteen_id: int
    counter_id: int | None
    staff_role: StaffRole
    is_active: bool
    created_at: datetime
    updated_at: datetime
    user_full_name: str | None = None
    user_email: str | None = None
    counter_name: str | None = None
    counter_number: int | None = None

    model_config = ConfigDict(from_attributes=True)

    @classmethod
    def from_entity(cls, assignment: "CanteenStaff") -> "StaffAssignmentResponse":
        """Builds response with safe user and counter details if loaded."""
        user = getattr(assignment, "user", None)
        counter = getattr(assignment, "counter", None)
        return cls(
            id=assignment.id,
            user_id=assignment.user_id,
            canteen_id=assignment.canteen_id,
            counter_id=assignment.counter_id,
            staff_role=assignment.staff_role,
            is_active=assignment.is_active,
            created_at=assignment.created_at,
            updated_at=assignment.updated_at,
            user_full_name=user.full_name if user else None,
            user_email=user.email if user else None,
            counter_name=counter.name if counter else None,
            counter_number=counter.counter_number if counter else None,
        )
