"""Process-local Prometheus metrics with bounded, low-cardinality labels."""

from __future__ import annotations

import time
import contextvars
from functools import wraps

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram
from prometheus_client.metrics import MetricWrapperBase


REGISTRY = CollectorRegistry(auto_describe=True)
_METRICS_COLLECTION_ENABLED = True
_order_commit_context: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "sqms_order_creation_committed", default=False
)

HTTP_REQUESTS = Counter(
    "sqms_http_requests_total", "Completed HTTP requests.",
    ("method", "route", "status_class", "outcome"), registry=REGISTRY,
)
HTTP_REQUEST_DURATION = Histogram(
    "sqms_http_request_duration_seconds", "HTTP request duration in seconds.",
    ("method", "route"),
    buckets=(0.01, 0.025, 0.05, 0.1, 0.3, 0.5, 1.0, 2.5, 5.0, 10.0), registry=REGISTRY,
)
HTTP_REQUESTS_IN_PROGRESS = Gauge(
    "sqms_http_requests_in_progress", "HTTP requests currently being handled.",
    ("method",), registry=REGISTRY,
)

AUTH_ATTEMPTS = Counter(
    "sqms_authentication_attempts_total", "Login attempts by bounded outcome.",
    ("outcome",), registry=REGISTRY,
)
AUTH_DURATION = Histogram(
    "sqms_authentication_duration_seconds", "Login request duration in seconds.",
    buckets=(0.01, 0.025, 0.05, 0.1, 0.3, 0.5, 1.0, 2.5, 5.0), registry=REGISTRY,
)
AUTH_TOKEN_REJECTIONS = Counter(
    "sqms_authentication_token_rejections_total", "Rejected bearer tokens.",
    ("reason",), registry=REGISTRY,
)
RATE_LIMIT_DECISIONS = Counter(
    "sqms_rate_limit_decisions_total", "Shared rate-limit decisions.",
    ("bucket", "outcome"), registry=REGISTRY,
)
RATE_LIMIT_DURATION = Histogram(
    "sqms_rate_limit_operation_duration_seconds", "Redis-backed rate-limit operation duration.",
    ("bucket",), registry=REGISTRY,
)

DB_POOL_CHECKED_OUT = Gauge(
    "sqms_db_pool_connections_checked_out", "Database pool connections currently checked out.", registry=REGISTRY,
)
DB_POOL_IDLE = Gauge(
    "sqms_db_pool_connections_idle", "Database pool connections currently idle in the pool.", registry=REGISTRY,
)
DB_POOL_CAPACITY = Gauge(
    "sqms_db_pool_connections_capacity", "Configured SQLAlchemy pool capacity including overflow.", registry=REGISTRY,
)
DB_POOL_OVERFLOW_ACTIVE = Gauge(
    "sqms_db_pool_connections_overflow_active", "Currently checked-out overflow connections.", registry=REGISTRY,
)
DB_POOL_OVERFLOW_CAPACITY = Gauge(
    "sqms_db_pool_connections_overflow_capacity", "Configured SQLAlchemy overflow capacity.", registry=REGISTRY,
)
DB_POOL_TIMEOUTS = Counter(
    "sqms_db_pool_timeouts_total", "Observed SQLAlchemy pool checkout timeouts.", registry=REGISTRY,
)
DB_QUERY_DURATION = Histogram(
    "sqms_db_query_duration_seconds", "SQL execution duration in seconds, including driver execution.",
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.3, 0.5, 1.0, 2.5, 5.0), registry=REGISTRY,
)
DB_QUERY_ERRORS = Counter(
    "sqms_db_query_errors_total", "SQL execution errors.", registry=REGISTRY,
)
DB_TRANSACTIONS = Counter(
    "sqms_db_transactions_total", "Database transaction endings by outcome.",
    ("outcome",), registry=REGISTRY,
)
DB_TRANSACTION_DURATION = Histogram(
    "sqms_db_transaction_duration_seconds", "Database transaction duration in seconds.",
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.3, 0.5, 1.0, 2.5, 5.0, 10.0), registry=REGISTRY,
)

REDIS_OPERATIONS = Counter(
    "sqms_redis_operations_total", "Redis operations by bounded category and outcome.",
    ("operation", "outcome"), registry=REGISTRY,
)
REDIS_OPERATION_DURATION = Histogram(
    "sqms_redis_operation_duration_seconds", "Redis operation duration in seconds.",
    ("operation",), buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.3, 0.5, 1.0, 2.5), registry=REGISTRY,
)
REDIS_CONNECTION_FAILURES = Counter(
    "sqms_redis_connection_failures_total", "Redis connection and timeout failures.", registry=REGISTRY,
)
REDIS_COMMAND_FAILURES = Counter(
    "sqms_redis_command_failures_total", "Redis command failures other than connection failures.", registry=REGISTRY,
)
REDIS_PUBLICATION_FAILURES = Counter(
    "sqms_redis_publication_failures_total", "Redis Pub/Sub publication failures.", registry=REGISTRY,
)
REDIS_AVAILABLE = Gauge("sqms_redis_available", "Whether the application's Redis client is connected.", registry=REGISTRY)
REDIS_SUBSCRIBER_CONNECTED = Gauge(
    "sqms_redis_pubsub_subscriber_connected", "Whether the Redis Pub/Sub subscriber is connected.", registry=REGISTRY,
)
REDIS_RECONNECTS = Counter(
    "sqms_redis_pubsub_reconnection_attempts_total", "Redis Pub/Sub reconnection attempts.", registry=REGISTRY,
)

WS_CONNECTIONS_ACTIVE = Gauge(
    "sqms_websocket_connections_active", "Active authenticated WebSocket connections in this process.", registry=REGISTRY,
)
WS_CONNECTIONS = Counter(
    "sqms_websocket_connections_total", "Authenticated WebSocket connections accepted.", registry=REGISTRY,
)
WS_DISCONNECTS = Counter(
    "sqms_websocket_disconnects_total", "Authenticated WebSocket disconnects by bounded reason.",
    ("reason",), registry=REGISTRY,
)
WS_HANDSHAKE_DURATION = Histogram(
    "sqms_websocket_handshake_duration_seconds", "WebSocket authentication and handshake duration in seconds.",
    ("outcome",), buckets=(0.01, 0.025, 0.05, 0.1, 0.3, 0.5, 1.0, 2.5, 5.0), registry=REGISTRY,
)
WS_MESSAGES_RECEIVED = Counter(
    "sqms_websocket_messages_received_total", "Received WebSocket messages by bounded category.",
    ("category",), registry=REGISTRY,
)
WS_MESSAGES_SENT = Counter(
    "sqms_websocket_messages_sent_total", "Server-side WebSocket send calls completed by bounded category.",
    ("category",), registry=REGISTRY,
)
WS_SEND_DURATION = Histogram(
    "sqms_websocket_server_send_duration_seconds", "Duration of server-side WebSocket send calls; not client receipt latency.",
    ("category",), buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.3, 0.5, 1.0), registry=REGISTRY,
)
WS_DELIVERY_FAILURES = Counter(
    "sqms_websocket_delivery_failures_total", "Failed local WebSocket send calls by bounded category.",
    ("category",), registry=REGISTRY,
)
WS_TICKET_REJECTIONS = Counter(
    "sqms_websocket_ticket_rejections_total", "Rejected WebSocket tickets by bounded reason.",
    ("reason",), registry=REGISTRY,
)

ORDER_COMMITTED = Counter("sqms_orders_committed_total", "Orders committed in PostgreSQL.", registry=REGISTRY)
ORDER_CREATION_DURATION = Histogram(
    "sqms_order_creation_duration_seconds", "Order creation service duration in seconds.",
    buckets=(0.01, 0.025, 0.05, 0.1, 0.3, 0.5, 1.0, 2.5, 5.0), registry=REGISTRY,
)
ORDER_REJECTIONS = Counter(
    "sqms_order_rejections_total", "Order creation failures by bounded exception category.",
    ("reason",), registry=REGISTRY,
)
ORDER_IDEMPOTENCY_REPLAYS = Counter(
    "sqms_order_idempotency_replays_total", "Requests returning an existing idempotent order.", registry=REGISTRY,
)
ORDER_TRANSACTION_ROLLBACKS = Counter(
    "sqms_order_transaction_rollbacks_total", "Order-creation transactions explicitly rolled back.", registry=REGISTRY,
)
ORDER_STATUS_TRANSITIONS = Counter(
    "sqms_order_status_transitions_total", "Committed order status transitions.",
    ("from_status", "to_status"), registry=REGISTRY,
)
QUEUE_ADVANCEMENTS = Counter("sqms_queue_advancements_total", "Committed queue token advancements.", registry=REGISTRY)
QUEUE_ADVANCEMENT_CONFLICTS = Counter(
    "sqms_queue_advancement_conflicts_total", "Queue advancement conflicts.", registry=REGISTRY,
)
SESSION_OPENINGS = Counter("sqms_session_openings_total", "Committed service session openings.", registry=REGISTRY)
SESSION_CLOSURES = Counter("sqms_session_closures_total", "Committed service session closures.", registry=REGISTRY)

PROCESS_CPU_SECONDS = Counter("sqms_process_cpu_seconds_total", "Process CPU time consumed in seconds.", registry=REGISTRY)
PROCESS_CPU_CORES = Gauge(
    "sqms_process_cpu_utilization_cores", "Process CPU utilization in core-equivalents over the last sample interval.", registry=REGISTRY,
)
PROCESS_RSS = Gauge("sqms_process_resident_memory_bytes", "Current process resident set size in bytes.", registry=REGISTRY)
PROCESS_UPTIME = Gauge("sqms_process_uptime_seconds", "Application process uptime in seconds.", registry=REGISTRY)
HOST_AVAILABLE_MEMORY = Gauge("sqms_host_available_memory_bytes", "Available host memory in bytes.", registry=REGISTRY)


def safe_ws_category(value: object) -> str:
    """Collapse arbitrary WebSocket event/message types into a fixed set."""
    allowed = {"connected", "ping", "pong", "error", "unknown", "order", "queue", "session", "assignment", "other"}
    if not isinstance(value, str):
        return "other"
    if value in allowed:
        return value
    if value.startswith("order."):
        return "order"
    if value.startswith("queue."):
        return "queue"
    if value.startswith("session."):
        return "session"
    if value in {"assignment.revoked", "user.privilege_changed"}:
        return "assignment"
    return "other"


def record_redis_unavailable(operation: str) -> None:
    REDIS_OPERATIONS.labels(operation=safe_redis_operation(operation), outcome="unavailable").inc()
    REDIS_AVAILABLE.set(0)


def record_redis_error(operation: str, exc: BaseException) -> None:
    REDIS_OPERATIONS.labels(operation=safe_redis_operation(operation), outcome="error").inc()
    REDIS_AVAILABLE.set(0)
    error_name = type(exc).__name__
    if error_name in {"ConnectionError", "TimeoutError", "BusyLoadingError", "ConnectionResetError", "OSError"}:
        REDIS_CONNECTION_FAILURES.inc()
    else:
        REDIS_COMMAND_FAILURES.inc()


def set_redis_state(connected: bool, subscriber: bool | None = None) -> None:
    REDIS_AVAILABLE.set(1 if connected else 0)
    if subscriber is not None:
        REDIS_SUBSCRIBER_CONNECTED.set(1 if subscriber else 0)


_REDIS_OPERATION_NAMES = {
    "ping", "health", "pubsub_subscribe", "pubsub_read", "reconnect_ping", "publish",
    "ticket_consume", "rate_limit", "other",
}


def safe_redis_operation(operation: str) -> str:
    return operation if operation in _REDIS_OPERATION_NAMES else "other"


def observe_order_creation(func):
    """Measure order creation and bounded failures without counting replay as a commit."""
    @wraps(func)
    async def wrapped(*args, **kwargs):
        if not _METRICS_COLLECTION_ENABLED:
            return await func(*args, **kwargs)
        started = time.perf_counter()
        commit_token = _order_commit_context.set(False)
        try:
            order = await func(*args, **kwargs)
            if getattr(order, "is_replayed", False):
                ORDER_IDEMPOTENCY_REPLAYS.inc()
            return order
        except Exception as exc:
            if not _order_commit_context.get():
                ORDER_REJECTIONS.labels(reason=classify_order_rejection(exc)).inc()
            raise
        finally:
            ORDER_CREATION_DURATION.observe(time.perf_counter() - started)
            _order_commit_context.reset(commit_token)

    return wrapped


def mark_order_committed() -> None:
    """Record a durable creation immediately after the authoritative commit."""
    ORDER_COMMITTED.inc()
    _order_commit_context.set(True)


def classify_order_rejection(exc: BaseException) -> str:
    name = type(exc).__name__
    mapping = {
        "OrderPriceChangedError": "price_changed", "MenuItemUnavailableError": "unavailable_item",
        "IdempotencyKeyConflictError": "idempotency_conflict", "IdempotencyPayloadConflictError": "idempotency_conflict",
        "IdempotencyUserMismatchError": "idempotency_conflict", "InvalidIdempotencyKeyError": "invalid_key",
        "EmptyOrderError": "invalid_order", "OrderSessionNotActiveError": "inactive_session",
        "OrderSessionNotFoundError": "not_found", "MenuItemNotFoundError": "not_found",
        "InactiveCanteenCounterError": "inactive_resource", "IntegrityError": "integrity_error",
    }
    return mapping.get(name, "other")


class _NoopMetricChild:
    def inc(self, *_args, **_kwargs) -> None:
        return None

    def observe(self, *_args, **_kwargs) -> None:
        return None

    def set(self, *_args, **_kwargs) -> None:
        return None

    def dec(self, *_args, **_kwargs) -> None:
        return None


class _MetricChild:
    def __init__(self, metric, child):
        self._metric = metric
        self._child = child

    def inc(self, *args, **kwargs) -> None:
        if _METRICS_COLLECTION_ENABLED:
            self._child.inc(*args, **kwargs)

    def observe(self, *args, **kwargs) -> None:
        if _METRICS_COLLECTION_ENABLED:
            self._child.observe(*args, **kwargs)

    def set(self, *args, **kwargs) -> None:
        if _METRICS_COLLECTION_ENABLED:
            self._child.set(*args, **kwargs)

    def dec(self, *args, **kwargs) -> None:
        if _METRICS_COLLECTION_ENABLED:
            self._child.dec(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._child, name)


class _MetricHandle:
    def __init__(self, metric):
        self._metric = metric

    def labels(self, *args, **kwargs):
        if not _METRICS_COLLECTION_ENABLED:
            return _NoopMetricChild()
        return _MetricChild(self._metric, self._metric.labels(*args, **kwargs))

    def inc(self, *args, **kwargs) -> None:
        if _METRICS_COLLECTION_ENABLED:
            self._metric.inc(*args, **kwargs)

    def observe(self, *args, **kwargs) -> None:
        if _METRICS_COLLECTION_ENABLED:
            self._metric.observe(*args, **kwargs)

    def set(self, *args, **kwargs) -> None:
        if _METRICS_COLLECTION_ENABLED:
            self._metric.set(*args, **kwargs)

    def dec(self, *args, **kwargs) -> None:
        if _METRICS_COLLECTION_ENABLED:
            self._metric.dec(*args, **kwargs)

    def set_function(self, *args, **kwargs) -> None:
        self._metric.set_function(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._metric, name)


for _metric_name, _metric in tuple(globals().items()):
    if isinstance(_metric, MetricWrapperBase):
        globals()[_metric_name] = _MetricHandle(_metric)


def set_metrics_collection_enabled(enabled: bool) -> None:
    """Enable or disable metric updates without changing security or application behavior."""
    global _METRICS_COLLECTION_ENABLED
    _METRICS_COLLECTION_ENABLED = bool(enabled)


def metrics_collection_enabled() -> bool:
    return _METRICS_COLLECTION_ENABLED
