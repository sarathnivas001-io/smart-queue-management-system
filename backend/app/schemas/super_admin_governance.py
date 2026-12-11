from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models.enums import UserRole


class UserRoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: UserRole


class GlobalUserCreate(BaseModel):
    """Super Admin account provisioning payload; never returned in responses."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=150)
    role: UserRole

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: Any) -> Any:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("full_name")
    @classmethod
    def clean_full_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Full name cannot be empty or only whitespace.")
        return cleaned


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
