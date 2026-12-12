from pathlib import Path
import ipaddress
import re
from urllib.parse import urlsplit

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
    # direct preserves local development behavior. Production must explicitly
    # select trusted_cidrs or the conservative Render mode.
    PROXY_MODE: str = "direct"
    TRUSTED_PROXY_IPS: list[str] = []
    # Keep Uvicorn's own proxy-header layer limited to loopback even when a
    # deployment forgets the explicit --no-proxy-headers start option.
    FORWARDED_ALLOW_IPS: str = "127.0.0.1,::1"
    RENDER: bool = False
    RENDER_SERVICE_ID: str | None = None
    RENDER_EXTERNAL_HOSTNAME: str | None = None
    RENDER_EXTERNAL_URL: str | None = None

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
        """Validate security-sensitive runtime configuration before startup."""
        if self.LOG_LEVEL.upper() not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR, or CRITICAL.")
        if self.HEALTH_CHECK_TIMEOUT_SECONDS <= 0 or self.RESOURCE_METRICS_INTERVAL_SECONDS < 1:
            raise ValueError("Health timeout must be positive and resource metric interval must be at least one second.")

        if self.PROXY_MODE not in {"direct", "trusted_cidrs", "render_conservative"}:
            raise ValueError("PROXY_MODE must be direct, trusted_cidrs, or render_conservative.")
        try:
            proxy_networks = [ipaddress.ip_network(entry, strict=True) for entry in self.TRUSTED_PROXY_IPS]
        except ValueError as exc:
            raise ValueError("TRUSTED_PROXY_IPS must contain valid canonical IP addresses or CIDRs.") from exc
        if any(network.prefixlen == 0 for network in proxy_networks):
            raise ValueError("TRUSTED_PROXY_IPS must not contain IPv4 or IPv6 catch-all networks.")
        if self.PROXY_MODE == "trusted_cidrs" and not proxy_networks:
            raise ValueError("PROXY_MODE=trusted_cidrs requires at least one verified TRUSTED_PROXY_IPS network.")
        if self.PROXY_MODE != "trusted_cidrs" and proxy_networks:
            raise ValueError("TRUSTED_PROXY_IPS can only be set when PROXY_MODE=trusted_cidrs.")

        forwarded_allow_ips = [part.strip() for part in self.FORWARDED_ALLOW_IPS.split(",")]
        if not forwarded_allow_ips or any(not part for part in forwarded_allow_ips):
            raise ValueError("FORWARDED_ALLOW_IPS must be a comma-separated list of IP addresses.")
        if "*" in forwarded_allow_ips:
            if len(forwarded_allow_ips) != 1:
                raise ValueError("FORWARDED_ALLOW_IPS wildcard cannot be combined with individual addresses.")
            if self.ENVIRONMENT.lower() in ("production", "prod"):
                raise ValueError("Wildcard FORWARDED_ALLOW_IPS is prohibited in production.")
        else:
            try:
                forwarded_addresses = [ipaddress.ip_address(part) for part in forwarded_allow_ips]
            except ValueError as exc:
                raise ValueError("FORWARDED_ALLOW_IPS must contain valid IP addresses, not CIDRs or hostnames.") from exc
            if (
                self.ENVIRONMENT.lower() in ("production", "prod")
                and not all(address.is_loopback for address in forwarded_addresses)
            ):
                raise ValueError("Production FORWARDED_ALLOW_IPS must contain only loopback IP addresses.")

        if self.PROXY_MODE == "render_conservative":
            if self.ENVIRONMENT.lower() not in ("production", "prod"):
                raise ValueError("PROXY_MODE=render_conservative is only valid in production.")
            if not self.RENDER:
                raise ValueError("PROXY_MODE=render_conservative requires the Render runtime marker RENDER=true.")
            if not all((self.RENDER_SERVICE_ID, self.RENDER_EXTERNAL_HOSTNAME, self.RENDER_EXTERNAL_URL)):
                raise ValueError("Render proxy mode requires Render service ID, external hostname, and external URL markers.")
            if not self.RENDER_SERVICE_ID or self.RENDER_SERVICE_ID != self.RENDER_SERVICE_ID.strip():
                raise ValueError("RENDER_SERVICE_ID must be a nonempty exact runtime marker.")
            hostname = self.RENDER_EXTERNAL_HOSTNAME or ""
            if hostname != hostname.strip() or hostname.lower() != hostname or ":" in hostname or "/" in hostname:
                raise ValueError("RENDER_EXTERNAL_HOSTNAME must be a plain lowercase hostname.")
            if not _is_valid_host(hostname):
                raise ValueError("RENDER_EXTERNAL_HOSTNAME must be a valid DNS hostname.")
            try:
                ipaddress.ip_address(hostname)
            except ValueError:
                pass
            else:
                raise ValueError("RENDER_EXTERNAL_HOSTNAME must be a DNS hostname, not an IP address.")
            try:
                external_url = urlsplit(self.RENDER_EXTERNAL_URL or "")
                external_url_host = external_url.hostname
                external_url_port = external_url.port
            except ValueError as exc:
                raise ValueError("RENDER_EXTERNAL_URL must be a valid HTTPS URL.") from exc
            if (
                external_url.scheme != "https"
                or external_url_host != hostname
                or external_url_port not in (None, 443)
                or external_url.netloc not in {hostname, f"{hostname}:443"}
                or external_url.username is not None
                or external_url.password is not None
                or external_url.path not in ("", "/")
                or external_url.query
                or external_url.fragment
            ):
                raise ValueError("RENDER_EXTERNAL_URL must be the HTTPS origin for RENDER_EXTERNAL_HOSTNAME.")
            if hostname not in self.ALLOWED_HOSTS:
                raise ValueError("ALLOWED_HOSTS must include the exact RENDER_EXTERNAL_HOSTNAME.")
            if self.METRICS_ENABLED:
                raise ValueError("METRICS_ENABLED must be false in Render conservative proxy mode.")

        if self.METRICS_ENABLED:
            if not self.METRICS_ALLOWED_NETWORKS:
                raise ValueError("METRICS_ALLOWED_NETWORKS must contain at least one trusted network when metrics are enabled.")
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
                or any(
                    not _is_exact_https_origin(origin)
                    or _is_loopback_host(urlsplit(origin).hostname or "")
                    for origin in self.CORS_ALLOWED_ORIGINS
                )
            ):
                raise ValueError("Production CORS_ALLOWED_ORIGINS must contain explicit HTTPS origins and no wildcard.")
            if (
                not self.ALLOWED_HOSTS
                or any(not _is_valid_host(host) or _is_loopback_host(host) for host in self.ALLOWED_HOSTS)
            ):
                raise ValueError("Production ALLOWED_HOSTS must contain explicit hosts and no wildcard.")
            if (
                not self.CORS_ALLOWED_METHODS
                or "*" in self.CORS_ALLOWED_METHODS
                or not self.CORS_ALLOWED_HEADERS
                or "*" in self.CORS_ALLOWED_HEADERS
            ):
                raise ValueError("Production CORS methods and headers must be explicitly restricted.")
            if self.PROXY_MODE == "direct":
                raise ValueError("Production must explicitly select trusted_cidrs or render_conservative proxy mode.")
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


def _is_valid_host(value: str) -> bool:
    """Accept only exact DNS names or IP literals; no wildcard/port syntax."""
    if not value or value != value.strip() or value.lower() != value or "*" in value or ":" in value:
        return False
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        pass
    if len(value) > 253 or value.endswith("."):
        return False
    labels = value.split(".")
    return all(
        label and len(label) <= 63
        and re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?", label)
        for label in labels
    )


def _is_loopback_host(value: str) -> bool:
    if value.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


def _is_exact_https_origin(value: str) -> bool:
    if not value or value != value.strip() or "*" in value:
        return False
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        return False
    return bool(
        parsed.scheme == "https"
        and host
        and _is_valid_host(host)
        and port is None
        and parsed.username is None
        and parsed.password is None
        and parsed.path == ""
        and not parsed.query
        and not parsed.fragment
        and parsed.netloc == host
        and value == f"https://{host}"
    )

settings = Settings()
