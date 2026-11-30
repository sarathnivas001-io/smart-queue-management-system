from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models.enums import UserRole


class UserRegister(BaseModel):
    """Schema for public customer self-registration."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(
        ...,
        min_length=8,
        max_length=128,
        description="Plain-text password (minimum 8 characters, maximum 128 characters)",
    )
    full_name: str = Field(
        ...,
        min_length=1,
        max_length=150,
        description="User full legal or display name",
    )
    phone_number: str | None = Field(
        default=None,
        max_length=20,
        description="Optional contact telephone number",
    )

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, v: Any) -> Any:
        """Strips whitespace and converts email to lowercase."""
        if isinstance(v, str):
            return v.strip().lower()
        return v

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, v: str) -> str:
        """Validates that full_name is non-empty after stripping."""
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Full name cannot be empty or only whitespace.")
        return cleaned


class UserResponse(BaseModel):
    """Safe user profile response schema that never exposes hashed_password."""

    id: int
    email: str
    full_name: str
    phone_number: str | None
    role: UserRole
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class Token(BaseModel):
    """OAuth2 / Bearer token response schema."""

    access_token: str
    token_type: str = "bearer"


class TokenPayload(BaseModel):
    """Schema representing the validated claims within an access token."""

    sub: str = Field(..., description="Subject claim containing the user ID as a string")
    iat: int = Field(..., description="Issued-at timestamp (epoch integer)")
    exp: int = Field(..., description="Expiration timestamp (epoch integer)")
