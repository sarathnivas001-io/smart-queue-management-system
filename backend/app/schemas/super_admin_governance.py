from datetime import datetime

from pydantic import BaseModel, ConfigDict
from pydantic import Field

from app.models.enums import UserRole


class UserRoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: UserRole


class UserStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class CanteenAdminAssignmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(gt=0)


class CanteenAdminAssignmentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class GlobalUserSummary(BaseModel):
    id: int
    email: str
    full_name: str
    role: UserRole
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AuditLogResponse(BaseModel):
    id: int
    actor_user_id: int | None
    actor_label: str
    action: str
    target_type: str
    target_id: str
    outcome: str
    details: dict
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CanteenAdminAssignmentResponse(BaseModel):
    assignment_id: int
    canteen_id: int
    user_id: int
    full_name: str
    email: str
    user_is_active: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_entity(cls, assignment):
        user = assignment.user
        return cls(
            assignment_id=assignment.id,
            canteen_id=assignment.canteen_id,
            user_id=assignment.user_id,
            full_name=user.full_name,
            email=user.email,
            user_is_active=user.is_active,
            is_active=assignment.is_active,
            created_at=assignment.created_at,
            updated_at=assignment.updated_at,
        )
