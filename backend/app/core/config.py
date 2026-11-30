from pathlib import Path
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Base directory pointing to the backend root directory
BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    PROJECT_NAME: str = "Smart Queue Management System"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    API_V1_STR: str = "/api/v1"

    # PostgreSQL Database URL using asyncpg
    # Example: postgresql+asyncpg://postgres:password@localhost:5432/sqms_db
    DATABASE_URL: str = Field(repr=False)

    # Redis Configuration
    # Example: redis://localhost:6379/0
    REDIS_URL: str = Field(default="redis://localhost:6379/0", repr=False)
    REDIS_EVENTS_CHANNEL: str = "sqms:events"
    REDIS_SINGLE_USE_TICKETS: bool = False
    REDIS_TICKET_FAIL_CLOSED: bool = False

    # Event Deduplication
    EVENT_DEDUPLICATION_WINDOW_SECONDS: int = 60
    EVENT_DEDUPLICATION_MAX_ENTRIES: int = 10000

    # Security / JWT Authentication
    SECRET_KEY: str = Field(repr=False)
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    @model_validator(mode="after")
    def validate_production_secret(self) -> "Settings":
        """Ensures insecure placeholder secrets cannot be used in production."""
        if self.ENVIRONMENT.lower() in ("production", "prod"):
            insecure_placeholders = {
                "change-this-secret-key-in-production",
                "secret",
                "changeme",
                "password",
            }
            if self.SECRET_KEY in insecure_placeholders or len(self.SECRET_KEY) < 32:
                raise ValueError(
                    "In production, SECRET_KEY must be a cryptographically secure key of at least 32 characters."
                )
        return self

    model_config = SettingsConfigDict(
        env_file=(BASE_DIR / ".env", ".env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()
