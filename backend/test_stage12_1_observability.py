"""Targeted Stage 12.1 checks; refuses every database except its exact owned test target."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import os
import statistics
import time
import uuid
from decimal import Decimal
from urllib.parse import urlencode
from collections import defaultdict, deque

from fastapi import HTTPException, Request
from starlette.routing import compile_path
from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url

from app.core.config import settings
from app.core.redis import redis_manager
from app.core.security import create_websocket_ticket, get_password_hash_sync
from app.core.websocket import ConnectionManager, connection_manager
from app.database import AsyncSessionLocal, engine
from app.main import app as fastapi_app
from app.models.canteen import Canteen, Counter
from app.models.enums import OrderStatus, UserRole
from app.models.menu import Category, MenuItem
from app.models.order import Order, OrderItem
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User
from app.observability.logging import (
    CorrelationAndRedactionFilter,
    StructuredJSONFormatter,
    request_id_context,
)
from app.observability.metrics import (
    AUTH_ATTEMPTS,
    AUTH_DURATION,
    AUTH_TOKEN_REJECTIONS,
    DB_POOL_CHECKED_OUT,
    DB_POOL_IDLE,
    DB_QUERY_DURATION,
    HTTP_REQUESTS,
    HTTP_REQUEST_DURATION,
    HTTP_REQUESTS_IN_PROGRESS,
    ORDER_COMMITTED,
    ORDER_CREATION_DURATION,
    ORDER_IDEMPOTENCY_REPLAYS,
    ORDER_REJECTIONS,
    ORDER_STATUS_TRANSITIONS,
    ORDER_TRANSACTION_ROLLBACKS,
    PROCESS_RSS,
    QUEUE_ADVANCEMENTS,
    QUEUE_ADVANCEMENT_CONFLICTS,
    RATE_LIMIT_DECISIONS,
    RATE_LIMIT_DURATION,
    REDIS_CONNECTION_FAILURES,
    REDIS_OPERATION_DURATION,
    SESSION_CLOSURES,
    SESSION_OPENINGS,
    WS_CONNECTIONS,
    WS_CONNECTIONS_ACTIVE,
    WS_DELIVERY_FAILURES,
    WS_DISCONNECTS,
    WS_HANDSHAKE_DURATION,
    WS_MESSAGES_RECEIVED,
    WS_MESSAGES_SENT,
    WS_TICKET_REJECTIONS,
    REGISTRY,
    set_metrics_collection_enabled,
)
from app.observability.middleware import normalized_route, request_observability_middleware
from app.observability.process import _windows_memory
from app.observability.redis import observe_redis_operation
from app.schemas.order import OrderCreate, OrderItemCreate
from app.schemas.queue import ServeNextRequest
from app.schemas.session import ServiceSessionCreate
from app.services import order_service
from app.core import rate_limit as rate_limit_module
from app.services.order_service import OrderCreationError, create_order, update_order_status
from app.services.session_service import close_session, create_service_session
from redis.exceptions import ConnectionError as RedisConnectionError

from test_stage8_websocket import ASGIWebSocketClient
import app.models  # noqa: F401
from app.routers.queue import serve_next_endpoint
import fakeredis.aioredis


TEST_DB_PREFIX = "sqms_test_"
PROTECTED_DATABASES = {
    "sqms_local", "sqms_test_qa_20261201", "sqms_test_stage12_1_20261203_f84b",
}
PROTECTED_DATABASE_PREFIXES = (
    "sqms_test_qa_", "sqms_test_stage12_1_", "sqms_test_stage114_",
    "sqms_test_codex_", "sqms_test_perf_", "sqms_test_stage12_2_",
)
TEST_DB_NAME = os.environ.get("SQMS_TEST_DATABASE", "")
TEST_REDIS_URL = os.environ.get("SQMS_TEST_REDIS_URL", "")


class Stage12FakeRedis(fakeredis.aioredis.FakeRedis):
    """Isolated fake for this run; emulates only the application's existing limit script."""

    def __init__(self):
        super().__init__(decode_responses=True)
        self._windows = defaultdict(deque)
        self._retry_keys: dict[str, float] = {}

    async def eval(self, _script, numkeys, *values):
        count = int(numkeys)
        keys = values[:count]
        limit = int(values[count])
        window_ms = int(values[count + 1])
        retry_key = str(values[count + 3])
        now_ms = time.monotonic() * 1000
        if retry_key and self._retry_keys.get(retry_key, 0) > now_ms:
            return [1, 0]
        retry_ms = 0
        for key in keys:
            window = self._windows[key]
            while window and window[0] <= now_ms - window_ms:
                window.popleft()
            if len(window) >= limit:
                retry_ms = max(retry_ms, window[0] + window_ms - now_ms)
        if retry_ms > 0:
            return [0, math.ceil(retry_ms / 1000)]
        for key in keys:
            self._windows[key].append(now_ms)
        if retry_key:
            self._retry_keys[retry_key] = now_ms + window_ms
        return [1, 0]


def sample_value(name: str, labels: dict[str, str] | None = None) -> float:
    expected = labels or {}
    for family in REGISTRY.collect():
        for sample in family.samples:
            if sample.name == name and sample.labels == expected:
                return float(sample.value)
    return 0.0


def require_test_isolation() -> None:
    parsed = make_url(settings.DATABASE_URL)
    if (not TEST_DB_NAME.startswith(TEST_DB_PREFIX) or TEST_DB_NAME in PROTECTED_DATABASES
            or TEST_DB_NAME.startswith(PROTECTED_DATABASE_PREFIXES)):
        raise SystemExit("Refusing: SQMS_TEST_DATABASE must name an unprotected disposable sqms_test_* database.")
    if parsed.database != TEST_DB_NAME or parsed.host not in {"localhost", "127.0.0.1", "::1"}:
        raise SystemExit("Refusing: DATABASE_URL must exactly target SQMS_TEST_DATABASE on loopback PostgreSQL.")
    redis_url = make_url(TEST_REDIS_URL) if TEST_REDIS_URL else None
    if (redis_url is None or settings.REDIS_URL != TEST_REDIS_URL
            or redis_url.host not in {"localhost", "127.0.0.1", "::1"}
            or not redis_url.database
            or int(redis_url.database) == 0 or redis_url.username or redis_url.password):
        raise SystemExit("Refusing: SQMS_TEST_REDIS_URL must match REDIS_URL and use credential-free loopback Redis on a non-default DB above 0.")
    if not settings.RATE_LIMIT_ENABLED:
        raise SystemExit("Refusing: rate limiting must remain enabled during Stage 12.1 verification.")
    if not settings.RATE_LIMIT_KEY_PREFIX.startswith("sqms:stage12_1:"):
        raise SystemExit("Refusing: Redis rate-limit keys must use the Stage 12.1 isolated prefix.")


async def call_http(method: str, path: str, *, headers: dict[str, str] | None = None,
                    form: dict[str, str] | None = None, peer: str = "127.0.0.1"):
    raw_path, _, query = path.partition("?")
    body = urlencode(form).encode() if form is not None else b""
    header_map = {key.lower(): value for key, value in (headers or {}).items()}
    header_map.setdefault("host", "localhost")
    if form is not None:
        header_map["content-type"] = "application/x-www-form-urlencoded"
    header_map["content-length"] = str(len(body))
    sent = False
    messages: list[dict] = []

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1", "method": method.upper(), "scheme": "http",
        "path": raw_path, "raw_path": raw_path.encode(), "query_string": query.encode(),
        "headers": [(key.encode(), value.encode()) for key, value in header_map.items()],
        "client": (peer, 43123), "server": ("testserver", 80),
    }
    await fastapi_app(scope, receive, send)
    start = next(message for message in messages if message["type"] == "http.response.start")
    content = b"".join(message.get("body", b"") for message in messages if message["type"] == "http.response.body")
    return start["status"], {key.decode().lower(): value.decode() for key, value in start["headers"]}, content


async def app_counts() -> dict[str, int]:
    async with AsyncSessionLocal() as db:
        current_db = await db.scalar(text("SELECT current_database()"))
        if current_db != TEST_DB_NAME:
            raise AssertionError("Active application engine points at an unexpected database.")
        models = (User, Canteen, Counter, Category, MenuItem, ServiceSession, Order, OrderItem, CanteenStaff)
        return {model.__tablename__: int(await db.scalar(select(func.count()).select_from(model))) for model in models}


async def test_http_middleware_exceptions() -> None:
    async def run_one(exception: BaseException, outcome: str, status_class: str):
        request = Request({
            "type": "http", "method": "GET", "scheme": "http", "path": "/private/12345",
            "raw_path": b"/private/12345", "query_string": b"", "headers": [],
            "client": ("127.0.0.1", 12345), "server": ("testserver", 80),
        })

        async def fail(_request):
            raise exception

        before = sample_value("sqms_http_requests_in_progress", {"method": "GET"})
        try:
            await request_observability_middleware(request, fail)
        except BaseException as actual:
            assert type(actual) is type(exception)
        else:
            raise AssertionError("Middleware must propagate the injected request failure.")
        after = sample_value("sqms_http_requests_in_progress", {"method": "GET"})
        assert after == before, "in-progress request gauge must decrement on failure/cancellation"
        assert sample_value("sqms_http_requests_total", {
            "method": "GET", "route": "unmatched", "status_class": status_class, "outcome": outcome,
        }) >= 1

    await run_one(RuntimeError("synthetic failure"), "exception", "5xx")
    await run_one(asyncio.CancelledError(), "cancelled", "4xx")


def test_prefixed_route_templates() -> None:
    scope = {
        "type": "http", "method": "GET", "scheme": "http", "path": "/api/v1/auth/login",
        "raw_path": b"/api/v1/auth/login", "query_string": b"", "headers": [],
        "client": ("127.0.0.1", 12345), "server": ("testserver", 80),
    }
    regex, template, _converters = compile_path("/login")
    scope["route"] = type("Route", (), {"path_format": template, "path": template, "path_regex": regex})()
    assert normalized_route(Request(scope)) == "/api/v1/auth/login"

    order_scope = dict(scope, path="/api/v1/orders/123456", raw_path=b"/api/v1/orders/123456")
    regex, template, _converters = compile_path("/{order_id}")
    order_scope["route"] = type("Route", (), {"path_format": template, "path": template, "path_regex": regex})()
    assert normalized_route(Request(order_scope)) == "/api/v1/orders/{order_id}"


def test_log_redaction() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(CorrelationAndRedactionFilter())
    handler.setFormatter(StructuredJSONFormatter())
    logger = logging.getLogger("sqms.stage12_1.redaction_test")
    old_propagate, old_level = logger.propagate, logger.level
    logger.propagate = False
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    token = request_id_context.set("stage12_1.safe-request-id")
    secrets_to_hide = ("sentinel-password", "sentinel-token", "sentinel-ticket", "sentinel-redis-pass", "sentinel-pg-pass")
    try:
        logger.warning(
            "password=sentinel-password access_token=sentinel-token ticket=sentinel-ticket "
            "redis://redis-user:sentinel-redis-pass@localhost:6379/0 "
            "postgresql+asyncpg://db-user:sentinel-pg-pass@localhost:5432/sqms_test"
        )
    finally:
        request_id_context.reset(token)
        logger.removeHandler(handler)
        logger.propagate, logger.level = old_propagate, old_level
        handler.close()
    record = json.loads(stream.getvalue())
    serialized = json.dumps(record)
    assert record["request_id"] == "stage12_1.safe-request-id"
    assert record["timestamp"].endswith("Z")
    assert all(secret not in serialized for secret in secrets_to_hide)


class FakeSocket:
    def __init__(self):
        self.messages: list[str] = []

    async def accept(self):
        return None

    async def send_text(self, message: str):
        self.messages.append(message)

    async def close(self, **_kwargs):
        return None


class BrokenSocket(FakeSocket):
    async def send_text(self, _message: str):
        raise RuntimeError("synthetic local send failure")


async def seed_minimal_fixture(run_id: str):
    async with AsyncSessionLocal() as db:
        customer = User(
            email=f"stage12-{run_id}@example.invalid", hashed_password=get_password_hash_sync("stage12-local-test-password"),
            full_name="Stage 12.1 Test Customer", role=UserRole.CUSTOMER, is_active=True,
        )
        super_admin = User(
            email=f"stage12-admin-{run_id}@example.invalid", hashed_password="non-login-test-fixture",
            full_name="Stage 12.1 Test Operator", role=UserRole.SUPER_ADMIN, is_active=True,
        )
        canteen = Canteen(name=f"Stage 12.1 {run_id}", code=f"S12T1{run_id[:12]}", is_active=True)
        db.add_all([customer, super_admin, canteen])
        await db.flush()
        counter = Counter(canteen_id=canteen.id, counter_number=1, name="Stage 12.1 Counter", is_active=True)
        category = Category(canteen_id=canteen.id, name="Stage 12.1 Category", is_active=True)
        db.add_all([counter, category])
        await db.flush()
        item = MenuItem(
            canteen_id=canteen.id, category_id=category.id, counter_id=counter.id,
            name="Stage 12.1 Test Item", price=Decimal("12.50"), is_available=True,
        )
        db.add(item)
        await db.commit()
        await db.refresh(customer)
        await db.refresh(super_admin)
        await db.refresh(canteen)
        await db.refresh(counter)
        await db.refresh(item)
        service_session = await create_service_session(
            db, counter.id, ServiceSessionCreate(session_name=f"Stage 12.1 {run_id[:12]}")
        )
        await db.refresh(service_session)
        return customer, super_admin, canteen, counter, item, service_session


async def verify_business_metrics(run_id: str) -> tuple[User, User, Canteen, Counter, MenuItem, ServiceSession]:
    customer, super_admin, canteen, counter, item, service_session = await seed_minimal_fixture(run_id)
    payload = OrderCreate(items=[OrderItemCreate(menu_item_id=item.id, quantity=1, confirmed_unit_price=Decimal("12.50"))])
    async with AsyncSessionLocal() as db:
        order = await create_order(db, customer, service_session.id, payload, f"stage12-{run_id}-key")
        assert getattr(order, "is_replayed", False) is False
        first_order_id = order.id
        replay = await create_order(db, customer, service_session.id, payload, f"stage12-{run_id}-key")
        assert replay.id == first_order_id and getattr(replay, "is_replayed", False) is True

        original_allocator = order_service.allocate_next_token

        async def duplicate_token(_db, _session_id):
            return order.token_number

        order_service.allocate_next_token = duplicate_token
        try:
            try:
                await create_order(db, customer, service_session.id, payload, f"stage12-{run_id}-rollback")
            except OrderCreationError:
                pass
            else:
                raise AssertionError("synthetic duplicate-token fixture must roll back")
        finally:
            order_service.allocate_next_token = original_allocator

        from app.routers.queue import serve_next_endpoint
        await serve_next_endpoint(
            canteen.id, counter.id, service_session.id,
            ServeNextRequest(expected_current_token=0), db, super_admin,
        )
        try:
            await serve_next_endpoint(
                canteen.id, counter.id, service_session.id,
                ServeNextRequest(expected_current_token=0), db, super_admin,
            )
        except HTTPException as exc:
            assert exc.status_code == 409
        else:
            raise AssertionError("stale queue token must be counted as a conflict")

        for status in (OrderStatus.PLACED, OrderStatus.IN_PREPARATION, OrderStatus.READY_FOR_PICKUP, OrderStatus.COMPLETED):
            order = await update_order_status(db, first_order_id, status, is_staff=True)
        await close_session(db, service_session)

    assert sample_value("sqms_orders_committed_total") == 1
    assert sample_value("sqms_order_idempotency_replays_total") == 1
    assert sample_value("sqms_order_transaction_rollbacks_total") == 1
    assert sample_value("sqms_order_status_transitions_total", {"from_status": "PENDING", "to_status": "PLACED"}) == 1
    assert sample_value("sqms_queue_advancements_total") == 1
    assert sample_value("sqms_queue_advancement_conflicts_total") == 1
    assert sample_value("sqms_session_openings_total") == 1
    assert sample_value("sqms_session_closures_total") == 1
    assert sample_value("sqms_order_creation_duration_seconds_count") >= 3
    assert sample_value("sqms_order_rejections_total", {"reason": "other"}) >= 1

    login_status, _, login_bytes = await call_http(
        "POST", "/api/v1/auth/login",
        form={"username": customer.email, "password": "stage12-local-test-password"},
    )
    assert login_status == 200
    access_token = json.loads(login_bytes)["access_token"]
    profile_status, _, _ = await call_http(
        "GET", "/api/v1/auth/me", headers={"authorization": f"Bearer {access_token}"},
    )
    assert profile_status == 200
    assert sample_value("sqms_authentication_attempts_total", {"outcome": "success"}) == 1
    return customer, super_admin, canteen, counter, item, service_session


async def verify_websockets(customer: User) -> None:
    assert connection_manager.get_connection_count() == 0
    invalid = ASGIWebSocketClient(fastapi_app, "/ws")
    connected, response = await invalid.connect()
    assert not connected and response["type"] == "websocket.close" and response.get("code") == 1008

    ticket = create_websocket_ticket(customer.id, expires_seconds=60)
    client = ASGIWebSocketClient(fastapi_app, "/ws", query_string=urlencode({"ticket": ticket}).encode())
    accepted, _response = await client.connect()
    assert accepted
    acknowledgement = await client.receive_json()
    assert acknowledgement.get("type") == "connected"
    assert engine.pool.checkedout() == 0, "authenticated long-lived socket must hold no database checkout"
    await client.send_json({"type": "ping"})
    assert (await client.receive_json()).get("type") == "pong"
    await client.close()
    assert connection_manager.get_connection_count() == 0

    manager = ConnectionManager()
    first, second = FakeSocket(), FakeSocket()
    await manager.connect(first, 800000001)
    await manager.connect(second, 800000002)
    await manager.send_personal_message({"event_type": "order.created", "payload": {"synthetic": True}}, 800000001)
    assert len(first.messages) == 1 and len(second.messages) == 0
    await manager.disconnect(first, 800000001)
    await manager.disconnect(second, 800000002)
    broken = BrokenSocket()
    await manager.connect(broken, 800000003)
    await manager.send_personal_message({"type": "unknown"}, 800000003)
    assert manager.get_connection_count() == 0

    assert sample_value("sqms_websocket_connections_total") >= 1
    assert sample_value("sqms_websocket_ticket_rejections_total", {"reason": "missing_ticket"}) == 1
    assert sample_value("sqms_websocket_handshake_duration_seconds_count", {"outcome": "accepted"}) == 1
    assert sample_value("sqms_websocket_handshake_duration_seconds_count", {"outcome": "rejected"}) == 1
    assert sample_value("sqms_websocket_messages_received_total", {"category": "ping"}) == 1
    assert sample_value("sqms_websocket_messages_sent_total", {"category": "connected"}) >= 1
    assert sample_value("sqms_websocket_messages_sent_total", {"category": "pong"}) == 1
    assert sample_value("sqms_websocket_disconnects_total", {"reason": "normal"}) == 3
    assert sample_value("sqms_websocket_delivery_failures_total", {"category": "unknown"}) == 1


async def verify_http_health_and_auth(run_id: str) -> None:
    from app.core.config import settings

    settings.METRICS_ALLOWED_NETWORKS = ["127.0.0.1/32"]
    settings.METRICS_ENABLED = False
    status_code, _, _ = await call_http("GET", "/metrics")
    assert status_code == 404
    status_code, headers, _ = await call_http("GET", "/health/live")
    assert status_code == 200 and headers.get("x-request-id")
    status_code, _, _ = await call_http("GET", "/health/db")
    assert status_code == 200
    status_code, _, body = await call_http("GET", "/health/ready")
    assert status_code == 200, body.decode(errors="replace")

    settings.METRICS_ENABLED = True
    status_code, _, body = await call_http("GET", "/")
    assert status_code == 200
    status_code, headers, metrics_bytes = await call_http("GET", "/metrics")
    assert status_code == 200
    assert headers["content-type"].startswith("text/plain; version=")
    metrics = metrics_bytes.decode()
    assert "# HELP sqms_http_requests_total" in metrics and "# TYPE sqms_http_requests_total counter" in metrics
    assert "# HELP sqms_http_request_duration_seconds" in metrics
    assert sample_value("sqms_http_requests_total", {
        "method": "GET", "route": "/", "status_class": "2xx", "outcome": "completed",
    }) == 1
    assert sample_value("sqms_http_request_duration_seconds_count", {"method": "GET", "route": "/"}) == 1
    assert "sqms_db_pool_connections_capacity 15.0" in metrics
    assert "sqms_process_resident_memory_bytes" in metrics
    assert "sqms_host_available_memory_bytes" in metrics
    assert "sqms_websocket_connections_active 0.0" in metrics
    assert "example.invalid" not in metrics

    blocked, _, _ = await call_http("GET", "/metrics", peer="192.0.2.17")
    assert blocked == 403
    unknown, _, _ = await call_http("GET", "/private/orders/123456")
    assert unknown == 404
    custom_method_status, _, _ = await call_http("CUSTOM", "/")
    assert custom_method_status == 405

    login_status, _, _ = await call_http(
        "POST", "/api/v1/auth/login", form={"username": f"missing-{run_id}@example.invalid", "password": "invalid-test-password"}
    )
    assert login_status == 401
    token_status, _, _ = await call_http(
        "GET", "/api/v1/auth/me", headers={"authorization": "Bearer invalid-stage12-token"}
    )
    assert token_status == 401
    assert sample_value("sqms_authentication_attempts_total", {"outcome": "invalid_credentials"}) == 1
    assert sample_value("sqms_authentication_duration_seconds_count") == 1
    assert sample_value("sqms_authentication_token_rejections_total", {"reason": "invalid_or_expired"}) == 1
    assert sample_value("sqms_http_requests_total", {
        "method": "GET", "route": "/api/v1/auth/me", "status_class": "4xx", "outcome": "completed",
    }) == 1
    assert sample_value("sqms_rate_limit_decisions_total", {"bucket": "login", "outcome": "allowed"}) >= 1
    assert sample_value("sqms_rate_limit_operation_duration_seconds_count", {"bucket": "login"}) >= 1
    first_limit, _ = await rate_limit_module.enforce_rate_limit("order-create", [f"synthetic-{run_id}"], 1, 30)
    second_limit, _ = await rate_limit_module.enforce_rate_limit("order-create", [f"synthetic-{run_id}"], 1, 30)
    assert first_limit and not second_limit
    assert sample_value("sqms_rate_limit_decisions_total", {
        "bucket": "order-create", "outcome": "rejected",
    }) == 1

    original_manager = rate_limit_module.redis_manager

    class BrokenRedis:
        async def eval(self, *_args, **_kwargs):
            raise RedisConnectionError("synthetic isolated test failure")

    rate_limit_module.redis_manager = type("Manager", (), {"client": BrokenRedis()})()
    try:
        try:
            await rate_limit_module.enforce_rate_limit("login", ["synthetic"], 1)
        except RuntimeError:
            pass
        else:
            raise AssertionError("Redis limiter failures must remain fail-closed")
    finally:
        rate_limit_module.redis_manager = original_manager
    assert sample_value("sqms_rate_limit_decisions_total", {"bucket": "login", "outcome": "unavailable"}) == 1
    assert sample_value("sqms_redis_connection_failures_total") >= 1
    assert sample_value("sqms_redis_operation_duration_seconds_count", {"operation": "rate_limit"}) >= 2

    try:
        async with observe_redis_operation("publish"):
            raise RedisConnectionError("synthetic publisher failure")
    except RedisConnectionError:
        pass

    await redis_manager.client.ping()
    status_code, _, _ = await call_http("GET", "/health/ready")
    assert status_code == 200
    assert sample_value("sqms_http_requests_total", {
        "method": "GET", "route": "/health/ready", "status_class": "2xx", "outcome": "completed",
    }) == 0
    assert sample_value("sqms_http_requests_total", {
        "method": "GET", "route": "unmatched", "status_class": "4xx", "outcome": "completed",
    }) >= 1
    assert str("123456") not in metrics


async def verify_workflow_and_scrape_safety(run_id: str):
    fixture = await verify_business_metrics(run_id)
    customer = fixture[0]
    await verify_websockets(customer)
    before = await app_counts()
    scraped = ""
    for _ in range(3):
        status_code, _, scrape_body = await call_http("GET", "/metrics")
        assert status_code == 200
        scraped = scrape_body.decode()
    after = await app_counts()
    assert before == after, "metrics scraping must not mutate application table counts"
    assert engine.pool.checkedout() == 0
    assert sample_value("sqms_db_pool_connections_checked_out") == 0
    assert sample_value("sqms_db_pool_connections_idle") >= 0
    assert sample_value("sqms_db_query_duration_seconds_count") > 0
    assert sample_value("sqms_process_resident_memory_bytes") > 0
    assert 'method="OTHER"' in scraped
    assert (_windows_memory()[1] or 0) > 0
    return before, after, fixture


async def cleanup_test_fixture(fixture, baseline_counts: dict[str, int]) -> dict[str, int]:
    customer, super_admin, canteen, counter, item, service_session = fixture
    async with AsyncSessionLocal() as db:
        order_ids = select(Order.id).where(Order.session_id == service_session.id)
        await db.execute(OrderItem.__table__.delete().where(OrderItem.order_id.in_(order_ids)))
        await db.execute(Order.__table__.delete().where(Order.session_id == service_session.id))
        await db.execute(ServiceSession.__table__.delete().where(ServiceSession.id == service_session.id))
        await db.execute(MenuItem.__table__.delete().where(MenuItem.id == item.id, MenuItem.canteen_id == canteen.id))
        await db.execute(Category.__table__.delete().where(Category.canteen_id == canteen.id))
        await db.execute(Counter.__table__.delete().where(Counter.id == counter.id, Counter.canteen_id == canteen.id))
        await db.execute(Canteen.__table__.delete().where(Canteen.id == canteen.id, Canteen.code == canteen.code))
        await db.execute(User.__table__.delete().where(User.id.in_([customer.id, super_admin.id])))
        await db.commit()
    counts = await app_counts()
    if counts != baseline_counts:
        raise AssertionError(f"Test fixture cleanup changed database baseline: expected={baseline_counts}, actual={counts}")
    return counts


async def measure_http_overhead() -> dict[str, dict[str, float]]:
    results: dict[str, dict[str, float]] = {}
    logging.getLogger("app.observability.middleware").setLevel(logging.WARNING)
    for label, enabled in (("collection_disabled", False), ("collection_enabled", True)):
        set_metrics_collection_enabled(enabled)
        for _ in range(8):
            await call_http("GET", "/")
        count_before = sample_value("sqms_http_requests_total", {
            "method": "GET", "route": "/", "status_class": "2xx", "outcome": "completed",
        })
        cpu_before = time.process_time()
        wall_started = time.perf_counter()
        memory_before = _windows_memory()[0] or 0
        latencies = []
        for _ in range(80):
            started = time.perf_counter()
            status_code, _, _ = await call_http("GET", "/")
            assert status_code == 200
            latencies.append((time.perf_counter() - started) * 1000)
        cpu_seconds = time.process_time() - cpu_before
        elapsed = time.perf_counter() - wall_started
        memory_after = _windows_memory()[0] or 0
        ordered = sorted(latencies)
        p95 = ordered[math.ceil(len(ordered) * 0.95) - 1]
        count_after = sample_value("sqms_http_requests_total", {
            "method": "GET", "route": "/", "status_class": "2xx", "outcome": "completed",
        })
        expected_delta = 80 if enabled else 0
        assert count_after - count_before == expected_delta
        results[label] = {
            "requests": 80,
            "mean_latency_ms": statistics.fmean(latencies),
            "p95_latency_ms": p95,
            "throughput_requests_per_second": 80 / elapsed,
            "cpu_seconds": cpu_seconds,
            "cpu_core_equivalents": cpu_seconds / elapsed,
            "rss_delta_bytes": memory_after - memory_before,
        }
    set_metrics_collection_enabled(True)
    return results


async def run() -> None:
    require_test_isolation()
    set_metrics_collection_enabled(True)
    await test_http_middleware_exceptions()
    test_prefixed_route_templates()
    test_log_redaction()
    initial = await app_counts()
    original_init = redis_manager.init

    async def initialize_test_redis():
        return await original_init(client=Stage12FakeRedis(), start_listener=True)

    redis_manager.init = initialize_test_redis
    try:
        async with fastapi_app.router.lifespan_context(fastapi_app):
            await verify_http_health_and_auth(uuid.uuid4().hex[:10])
            run_id = uuid.uuid4().hex
            before, after, fixture = await verify_workflow_and_scrape_safety(run_id)
            overhead = await measure_http_overhead()
            final_test_db_counts = await cleanup_test_fixture(fixture, initial)
            # Sample once after the HTTP comparison so process/host gauges contain current values.
            from app.observability.process import _sampler
            if _sampler is not None:
                _sampler.sample_once()
            status_code, _, metrics_bytes = await call_http("GET", "/metrics")
            assert status_code == 200
            exposition = metrics_bytes.decode()
            series_count = sum(1 for line in exposition.splitlines() if line.startswith("sqms_"))
            family_count = sum(1 for line in exposition.splitlines() if line.startswith("# TYPE sqms_"))
            print(json.dumps({
                "database": TEST_DB_NAME,
                "redis_backend": "fakeredis; isolated Redis configuration validated",
                "readiness": "pass against fake Redis and isolated PostgreSQL",
                "http_health_auth_rate_limit": "pass",
                "websocket_auth_ping_pong_recipient_isolation": "pass",
                "authenticated_websocket_checked_out_connections": engine.pool.checkedout(),
                "business_metric_verification": "pass",
                "metrics_scrape_db_counts_before": before,
                "metrics_scrape_db_counts_after": after,
                "database_baseline_counts": initial,
                "final_test_database_counts_after_owned_fixture_cleanup": final_test_db_counts,
                "metrics_families": family_count,
                "metrics_exposition_series": series_count,
                "metrics_exposition_bytes": len(metrics_bytes),
                "resource_sample_rss_bytes": int(sample_value("sqms_process_resident_memory_bytes")),
                "resource_sample_host_available_memory_bytes": int(_windows_memory()[1] or 0),
                "http_overhead_sample": overhead,
                "sample_metrics": "\n".join(exposition.splitlines()[:10]),
                "protected_database_access": "none",
            }, indent=2))
    finally:
        redis_manager.init = original_init


if __name__ == "__main__":
    asyncio.run(run())
