from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import UserRole


class UserRoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: UserRole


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
