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
    CORS_ALLOWED_ORIGINS: list[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    CORS_ALLOWED_METHODS: list[str] = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    CORS_ALLOWED_HEADERS: list[str] = ["Authorization", "Content-Type", "Accept", "Idempotency-Key"]
    ALLOWED_HOSTS: list[str] = ["localhost", "127.0.0.1"]
    TRUSTED_PROXY_IPS: list[str] = []

    # Internal observability settings. Metrics remain disabled unless explicitly enabled.
    METRICS_ENABLED: bool = False
    METRICS_COLLECTION_ENABLED: bool = True
    METRICS_ALLOWED_NETWORKS: list[str] = ["127.0.0.1/32", "::1/128"]
    STRUCTURED_LOGGING: bool = False
    LOG_LEVEL: str = "INFO"
    HEALTH_CHECK_TIMEOUT_SECONDS: float = 2.0
    RESOURCE_METRICS_ENABLED: bool = True
    RESOURCE_METRICS_INTERVAL_SECONDS: float = 5.0

    # Shared Redis rate limiting. Thresholds are requests per sliding window.
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_WINDOW_SECONDS: int = 60
    RATE_LIMIT_LOGIN_PER_MINUTE: int = 5
    RATE_LIMIT_REFRESH_PER_MINUTE: int = 10
    RATE_LIMIT_ORDER_PER_MINUTE: int = 10
    RATE_LIMIT_READ_PER_MINUTE: int = 120
    RATE_LIMIT_ADMIN_MUTATION_PER_MINUTE: int = 30
    RATE_LIMIT_WEBSOCKET_PER_MINUTE: int = 10
    # Allows isolated test runs to separate counters without changing policy.
    # The default preserves the established Redis key namespace.
    RATE_LIMIT_KEY_PREFIX: str = "sqms:rl"

    # PostgreSQL Database URL using asyncpg
    # Keep PostgreSQL credentials in private DATABASE_URL configuration, not source code.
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
        if self.LOG_LEVEL.upper() not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR, or CRITICAL.")
        if self.HEALTH_CHECK_TIMEOUT_SECONDS <= 0 or self.RESOURCE_METRICS_INTERVAL_SECONDS < 1:
            raise ValueError("Health timeout must be positive and resource metric interval must be at least one second.")
        if self.METRICS_ENABLED:
            if not self.METRICS_ALLOWED_NETWORKS:
                raise ValueError("METRICS_ALLOWED_NETWORKS must contain at least one trusted network when metrics are enabled.")
            import ipaddress
            try:
                networks = [ipaddress.ip_network(entry, strict=False) for entry in self.METRICS_ALLOWED_NETWORKS]
            except ValueError as exc:
                raise ValueError("METRICS_ALLOWED_NETWORKS must contain valid IP networks.") from exc
            if any(network.prefixlen == 0 for network in networks):
                raise ValueError("Unrestricted metrics networks are not allowed.")
        if self.ENVIRONMENT.lower() in ("production", "prod"):
            insecure_placeholders = {
                "change-this-secret-key-in-production",
                "secret",
                "changeme",
                "password",
            }
            if (
                self.SECRET_KEY in insecure_placeholders
                or any(term in self.SECRET_KEY.lower() for term in ("replace-with", "placeholder", "example"))
                or len(self.SECRET_KEY) < 32
            ):
                raise ValueError(
                    "In production, SECRET_KEY must be a cryptographically secure key of at least 32 characters."
                )
            if self.DEBUG:
                raise ValueError("DEBUG must be false in production.")
            if (
                not self.CORS_ALLOWED_ORIGINS
                or "*" in self.CORS_ALLOWED_ORIGINS
                or any("localhost" in origin or "127.0.0.1" in origin for origin in self.CORS_ALLOWED_ORIGINS)
                or any(not origin.startswith("https://") for origin in self.CORS_ALLOWED_ORIGINS)
            ):
                raise ValueError("Production CORS_ALLOWED_ORIGINS must contain explicit HTTPS origins and no wildcard.")
            if (
                not self.ALLOWED_HOSTS
                or "*" in self.ALLOWED_HOSTS
                or any(host.lower() in ("localhost", "127.0.0.1", "*") for host in self.ALLOWED_HOSTS)
            ):
                raise ValueError("Production ALLOWED_HOSTS must contain explicit hosts and no wildcard.")
            if (
                not self.CORS_ALLOWED_METHODS
                or "*" in self.CORS_ALLOWED_METHODS
                or not self.CORS_ALLOWED_HEADERS
                or "*" in self.CORS_ALLOWED_HEADERS
            ):
                raise ValueError("Production CORS methods and headers must be explicitly restricted.")
            if not self.TRUSTED_PROXY_IPS:
                raise ValueError("Production TRUSTED_PROXY_IPS must explicitly identify the HTTPS reverse proxy hops.")
            if not self.REDIS_SINGLE_USE_TICKETS or not self.REDIS_TICKET_FAIL_CLOSED:
                raise ValueError("Production WebSocket tickets must be single-use and fail closed when Redis is unavailable.")
            if not self.RATE_LIMIT_ENABLED:
                raise ValueError("Shared rate limiting must be enabled in production.")
            if any(value < 1 for value in (
                self.RATE_LIMIT_WINDOW_SECONDS,
                self.RATE_LIMIT_LOGIN_PER_MINUTE,
                self.RATE_LIMIT_REFRESH_PER_MINUTE,
                self.RATE_LIMIT_ORDER_PER_MINUTE,
                self.RATE_LIMIT_READ_PER_MINUTE,
                self.RATE_LIMIT_ADMIN_MUTATION_PER_MINUTE,
                self.RATE_LIMIT_WEBSOCKET_PER_MINUTE,
            )):
                raise ValueError("Rate-limit thresholds and window must be positive.")
        return self

    model_config = SettingsConfigDict(
        env_file=(BASE_DIR / ".env", ".env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()
