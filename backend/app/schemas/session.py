"""Pydantic schemas for Counter Service Session lifecycle."""

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.models.enums import SessionStatus


class ServiceSessionCreate(BaseModel):
    """Schema for creating and activating a new service session."""

    model_config = ConfigDict(extra="forbid")

    session_name: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Name or label for the session (e.g. Lunch Service, Breakfast Rush)",
    )

    @field_validator("session_name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Session name cannot be empty or only whitespace.")
        return cleaned


class ServiceSessionResponse(BaseModel):
    """Safe public representation of a counter service session."""

    id: int
    counter_id: int
    session_name: str
    status: SessionStatus
    start_time: datetime
    end_time: datetime | None
    last_token_number: int
    current_serving_token: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
