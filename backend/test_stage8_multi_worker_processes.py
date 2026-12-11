"""Real two-worker Redis Pub/Sub and WebSocket acceptance check.

Requires an explicitly isolated `sqms_test_*` PostgreSQL database and a
loopback Redis endpoint on a dedicated non-default port and logical database.
The suite creates uniquely named fixture records and removes only those
records. It never drops schemas or touches other Redis clients/data.
"""

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import json
import logging
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from urllib.parse import urlencode, urlparse

import redis.asyncio as aioredis
import websockets
from sqlalchemy import delete, select, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from websockets.exceptions import ConnectionClosedError, InvalidStatus
from prometheus_client.parser import text_string_to_metric_families
from app.observability.metrics_security import validate_exposition

from app.core.config import settings
from app.core.security import create_access_token, create_websocket_ticket
from app.models.canteen import Canteen, Counter
from app.models.enums import SessionStatus, StaffRole, UserRole
from app.models.menu import Category, MenuItem
from app.models.order import Order, OrderItem
from app.models.audit import AuditLog
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("stage8_multi_worker_verification")

WORKER1_PORT = 8101
WORKER2_PORT = 8102
WORKER_URLS = [f"http://127.0.0.1:{WORKER1_PORT}", f"http://127.0.0.1:{WORKER2_PORT}"]
MEMORY_GUARD_BYTES = 2 * 1024**3
METRIC_SNAPSHOT_DIR = os.environ.get("SQMS_METRIC_SNAPSHOT_DIR")
TEST_ID: str | None = None
TEST_CLIENT_NAMES: set[str] = set()
METRIC_SNAPSHOTS: list[dict] = []


def available_memory_bytes() -> int:
    from app.observability.process import _windows_memory, _posix_memory
    import sys
    value = (_windows_memory() if sys.platform == "win32" else _posix_memory())[1]
    if value is None:
        raise RuntimeError("Resource safety guard cannot read available host memory.")
    return value


def enforce_memory_guard(stage: str) -> int:
    available = available_memory_bytes()
    if available < MEMORY_GUARD_BYTES:
        raise RuntimeError(f"Memory guard breached at {stage}: {available} bytes available.")
    return available


def metric_values(exposition: str) -> dict[str, dict[str, float]]:
    wanted = {
        "sqms_redis_available", "sqms_redis_operation_duration_seconds_count",
        "sqms_redis_connection_failures_total", "sqms_redis_command_failures_total",
        "sqms_redis_operations_total", "sqms_rate_limit_decisions_total",
        "sqms_rate_limit_operation_duration_seconds_count",
        "sqms_websocket_connections_active", "sqms_websocket_messages_sent_total",
        "sqms_websocket_delivery_failures_total", "sqms_redis_pubsub_subscriber_connected",
        "sqms_redis_pubsub_reconnection_attempts_total",
        "sqms_db_pool_connections_checked_out", "sqms_db_pool_connections_capacity",
    }
    result = {}
    for family in text_string_to_metric_families(exposition):
        for sample in family.samples:
            if sample.name in wanted:
                result.setdefault(sample.name, {})[json.dumps(sample.labels, sort_keys=True)] = float(sample.value)
    return result


def capture_metrics(checkpoint: str) -> dict[int, dict]:
    if not METRIC_SNAPSHOT_DIR:
        return {}
    enforce_memory_guard(f"metrics snapshot {checkpoint}")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    snapshots = {}
    scan_errors = []
    for index, base_url in enumerate(WORKER_URLS, start=1):
        request = urllib.request.Request(f"{base_url}/metrics", headers={"Connection": "close"})
        with urllib.request.urlopen(request, timeout=2.0) as response:
            exposition = response.read().decode("utf-8")
            content_type = response.headers.get("Content-Type", "")
        try:
            validate_exposition(exposition)
            scan_result = "pass"
        except ValueError as exc:
            scan_result = "fail"
            scan_errors.append(f"process {index}: {exc}")
        record = {
            "timestamp_utc": timestamp, "checkpoint": checkpoint,
            "process": index, "target": f"127.0.0.1:{(WORKER1_PORT, WORKER2_PORT)[index-1]}",
            "content_type": content_type, "security_scan": scan_result,
            "metrics": metric_values(exposition),
        }
        path = os.path.join(METRIC_SNAPSHOT_DIR, f"{timestamp}-process-{index}-{checkpoint}.json")
        with open(path, "w", encoding="utf-8") as file:
            json.dump(record, file, indent=2, sort_keys=True)
        snapshots[index] = record
    METRIC_SNAPSHOTS.extend(snapshots.values())
    if scan_errors:
        raise AssertionError("Metrics security scan failed after preserving both snapshots: " + "; ".join(scan_errors))
    return snapshots


def validate_isolated_targets(database_url: str, redis_url: str) -> tuple[str, int, int]:
    db_name = make_url(database_url).database or ""
    redis_target = urlparse(redis_url)
    redis_host = (redis_target.hostname or "").lower()
    redis_port = redis_target.port or 6379
    redis_db = int((redis_target.path or "/0").lstrip("/") or "0")

    if not db_name.startswith("sqms_test_"):
        raise RuntimeError("Refusing verification: DATABASE_URL must target a sqms_test_* database.")
    if redis_host not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError("Refusing verification: Redis must bind to loopback.")
    if redis_port == 6379:
        raise RuntimeError("Refusing the default Redis port; use a dedicated non-default listener.")
    if redis_db == 0:
        raise RuntimeError("Refusing Redis database 0; use a dedicated logical test database.")
    return redis_host, redis_port, redis_db


def port_is_available(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def _request_json(url: str, method: str = "GET", headers: dict | None = None, body: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request_headers = dict(headers or {})
    if body is not None:
        request_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=8.0) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            payload = {"detail": payload}
        return exc.code, payload


def _request_form(url: str, form: dict[str, str]):
    request = urllib.request.Request(
        url,
        data=urlencode(form).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=8.0) as response:
            response.read()
            return response.status, dict(response.headers)
    except urllib.error.HTTPError as exc:
        exc.read()
        return exc.code, dict(exc.headers)


def _request_with_headers(url: str, method: str = "GET", headers: dict | None = None, body: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request_headers = dict(headers or {})
    if body is not None:
        request_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=8.0) as response:
            return response.status, json.loads(response.read().decode("utf-8")), dict(response.headers)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"detail": raw}
        return exc.code, payload, dict(exc.headers)


def _has_retry_after(headers: dict) -> bool:
    return any(key.lower() == "retry-after" and bool(value) for key, value in headers.items())


def _get_json(url: str, timeout: float = 2.0) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


async def wait_for_workers(processes: list[subprocess.Popen], timeout_seconds: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if any(process.poll() is not None for process in processes):
            raise RuntimeError("A Uvicorn worker exited before becoming healthy.")
        healthy = True
        for base_url in WORKER_URLS:
            try:
                data = await asyncio.to_thread(_get_json, f"{base_url}/health", 1.0)
                healthy = healthy and data.get("status") == "healthy"
            except Exception:
                healthy = False
        if healthy:
            return
        await asyncio.sleep(0.25)
    raise TimeoutError("Both isolated Uvicorn workers did not become healthy in time.")


async def request_ticket(base_url: str, user: User) -> tuple[int, dict]:
    token = create_access_token(user.id)
    return await asyncio.to_thread(
        _request_json,
        f"{base_url}/api/v1/ws/ticket",
        "POST",
        {"Authorization": f"Bearer {token}"},
        None,
    )


async def issue_ticket(base_url: str, user: User) -> str:
    status_code, response = await request_ticket(base_url, user)
    if status_code != 200 or "ticket" not in response:
        raise AssertionError(f"WebSocket ticket request failed with HTTP {status_code}: {response!r}")
    return response["ticket"]


async def connect_ws(base_url: str, ticket: str):
    ws_url = base_url.replace("http://", "ws://") + f"/ws?ticket={ticket}"
    return await websockets.connect(ws_url, open_timeout=5.0, close_timeout=2.0)


async def expect_ws_rejected(base_url: str, ticket: str, label: str) -> None:
    try:
        ws = await connect_ws(base_url, ticket)
    except (InvalidStatus, ConnectionClosedError):
        print(f"[PASS] {label} is rejected by the live worker.")
        return
    await ws.close()
    raise AssertionError(f"{label} was accepted by the live worker.")


async def create_order(base_url: str, user: User, canteen_id: int, counter_id: int, session_id: int, menu_item_id: int, idem_key: str) -> dict:
    url = f"{base_url}/api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/orders"
    status_code, response = await asyncio.to_thread(
        _request_json,
        url,
        "POST",
        {
            "Authorization": f"Bearer {create_access_token(user.id)}",
            "Idempotency-Key": idem_key,
        },
        {"items": [{"menu_item_id": menu_item_id, "quantity": 1, "confirmed_unit_price": "2.50"}], "special_instructions": "Gate 16 isolated test"},
    )
    if status_code != 201:
        raise AssertionError(f"Order mutation through {base_url} returned HTTP {status_code}: {response!r}")
    return response


async def receive_order_event(ws, expected_order: dict, audience: str) -> None:
    message = json.loads(await asyncio.wait_for(ws.recv(), timeout=8.0))
    if message.get("type") != "order.created" or not isinstance(message.get("data"), dict):
        raise AssertionError(f"Unexpected {audience} event: {message!r}")
    event_data = message["data"]
    if event_data.get("order_id") != expected_order.get("id"):
        raise AssertionError(f"{audience} received a different order event: {message!r}")
    if event_data.get("total_amount") != str(expected_order.get("total_amount")):
        raise AssertionError(f"{audience} received an incorrect order total: {message!r}")
    if audience == "customer":
        if set(event_data) - {"order_id", "order_number", "session_id", "token_number", "status", "total_amount", "placed_at"}:
            raise AssertionError(f"Customer event contains staff-only order fields: {message!r}")
    if audience == "staff":
        if "counter_id" not in event_data or "canteen_id" not in event_data or "items" not in event_data:
            raise AssertionError(f"Staff event is missing operational scope/data: {message!r}")
        if "idempotency_key" in event_data or "request_fingerprint" in event_data:
            raise AssertionError(f"Staff event exposed idempotency internals: {message!r}")


async def assert_no_event(ws, label: str, timeout: float = 0.7) -> None:
    try:
        await asyncio.wait_for(ws.recv(), timeout=timeout)
    except asyncio.TimeoutError:
        return
    raise AssertionError(f"Unexpected event was delivered to {label}.")


async def relevant_subscribers(redis_client, redis_db: int, expected_names: set[str]) -> list[dict]:
    clients = await redis_client.client_list(_type="PUBSUB")
    subscribers = [
        client for client in clients
        if str(client.get("db")) == str(redis_db)
        and int(client.get("sub", 0)) > 0
        and str(client.get("cmd", "")).lower() in {"subscribe", "psubscribe", "ssubscribe"}
    ]
    unexpected = [client for client in subscribers if str(client.get("name", "")) not in expected_names]
    if unexpected:
        raise RuntimeError("Refusing Pub/Sub interruption: DB contains subscribers not owned by this test run.")
    return subscribers


async def wait_for_subscribers(redis_client, redis_db: int, expected_names: set[str], timeout_seconds: float = 15.0) -> list[dict]:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        enforce_memory_guard("waiting for Pub/Sub subscribers")
        subscribers = await relevant_subscribers(redis_client, redis_db, expected_names)
        if len(subscribers) == len(expected_names) and {str(client.get("name")) for client in subscribers} == expected_names:
            return subscribers
        await asyncio.sleep(0.25)
    raise TimeoutError(f"Redis Pub/Sub subscribers did not recover to {len(expected_names)} connections.")


async def monitor_memory_guard(stop: asyncio.Event, owner: asyncio.Task) -> None:
    while not stop.is_set():
        try:
            enforce_memory_guard("continuous monitor")
        except Exception:
            owner.cancel()
            return
        try:
            await asyncio.wait_for(stop.wait(), timeout=0.5)
        except asyncio.TimeoutError:
            pass


async def run_multi_worker_verification() -> bool:
    print("=" * 70)
    print("STAGE 8.5: REAL MULTI-WORKER ORDER / REDIS / WEBSOCKET VERIFICATION")
    print("=" * 70)

    redis_url = os.environ.get("REDIS_URL", settings.REDIS_URL)
    redis_host, redis_port, redis_db = validate_isolated_targets(settings.DATABASE_URL, redis_url)
    initial_available = enforce_memory_guard("pre-launch")
    if not port_is_available(redis_port, redis_host):
        print(f"[BLOCKED] Dedicated Redis listener {redis_host}:{redis_port} is unavailable.")
        return False
    if port_is_available(WORKER1_PORT) or port_is_available(WORKER2_PORT):
        raise RuntimeError("Refusing to start workers because a test port is already occupied.")

    engine = create_async_engine(settings.DATABASE_URL)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    test_id = uuid.uuid4().hex
    global TEST_ID, TEST_CLIENT_NAMES
    TEST_ID = test_id
    TEST_CLIENT_NAMES = {f"sqms-s12-{test_id[:12]}-worker1", f"sqms-s12-{test_id[:12]}-worker2"}
    channel = f"sqms:test:multi-worker:{test_id}"
    users: list[User] = []
    processes: list[subprocess.Popen] = []
    log_handles = []
    redis_client = None
    ids: dict[str, int] = {}
    guard_stop = asyncio.Event()
    guard_task = asyncio.create_task(monitor_memory_guard(guard_stop, asyncio.current_task()))

    try:
        async with session_factory() as db:
            primary = User(email=f"stage8-multi-{test_id}-primary@acceptance.test", hashed_password="not-used", full_name="Stage 8 Customer", role=UserRole.CUSTOMER, is_active=True)
            unrelated = User(email=f"stage8-multi-{test_id}-unrelated@acceptance.test", hashed_password="not-used", full_name="Stage 8 Unrelated", role=UserRole.CUSTOMER, is_active=True)
            rate_limited = User(email=f"stage8-multi-{test_id}-rate-limit@acceptance.test", hashed_password="not-used", full_name="Stage 8 Rate Limit Customer", role=UserRole.CUSTOMER, is_active=True)
            staff = User(email=f"stage8-multi-{test_id}-staff@acceptance.test", hashed_password="not-used", full_name="Stage 8 Operator", role=UserRole.STAFF, is_active=True)
            super_admin = User(email=f"stage8-multi-{test_id}-admin@acceptance.test", hashed_password="not-used", full_name="Stage 8 Revocation Admin", role=UserRole.SUPER_ADMIN, is_active=True)
            governance_admin = User(email=f"stage8-multi-{test_id}-governance@acceptance.test", hashed_password="not-used", full_name="Stage 8 Governance Admin", role=UserRole.SUPER_ADMIN, is_active=True)
            canteen = Canteen(name=f"Stage 8 {test_id[:10]}", code=f"G16-{test_id[:20]}", is_active=True)
            db.add_all([primary, unrelated, rate_limited, staff, super_admin, governance_admin, canteen])
            await db.flush()
            counter = Counter(canteen_id=canteen.id, counter_number=1, name="Gate 16 Counter", is_active=True)
            counter2 = Counter(canteen_id=canteen.id, counter_number=2, name="Gate 16 Unrelated Counter", is_active=True)
            category = Category(canteen_id=canteen.id, name="Gate 16 Category", is_active=True)
            db.add_all([counter, counter2, category])
            await db.flush()
            item = MenuItem(canteen_id=canteen.id, counter_id=counter.id, category_id=category.id, name="Gate 16 Item", price=Decimal("2.50"), is_available=True)
            session = ServiceSession(counter_id=counter.id, session_name="Gate 16 Active Session", status=SessionStatus.ACTIVE, last_token_number=0, current_serving_token=0)
            assignment = CanteenStaff(user_id=staff.id, canteen_id=canteen.id, counter_id=counter.id, staff_role=StaffRole.OPERATOR, is_active=True)
            unrelated_assignment = CanteenStaff(user_id=staff.id, canteen_id=canteen.id, counter_id=counter2.id, staff_role=StaffRole.OPERATOR, is_active=True)
            db.add_all([item, session, assignment, unrelated_assignment])
            await db.commit()
            for obj in (primary, unrelated, rate_limited, staff, super_admin, governance_admin, canteen, counter, counter2, category, item, session, assignment, unrelated_assignment):
                await db.refresh(obj)
            users = [primary, unrelated, staff, rate_limited]
            ids = {
                "canteen": canteen.id,
                "counter": counter.id,
                "category": category.id,
                "item": item.id,
                "session": session.id,
                "counter2": counter2.id,
                "assignment": assignment.id,
                "unrelated_assignment": unrelated_assignment.id,
                "super_admin": super_admin.id,
                "governance_admin": governance_admin.id,
            }

        for index, port in enumerate((WORKER1_PORT, WORKER2_PORT), start=1):
            enforce_memory_guard(f"before worker {index} launch")
            worker_env = os.environ.copy()
            worker_env.update({
                "DATABASE_URL": settings.DATABASE_URL,
                "DEBUG": "False",
                "REDIS_URL": redis_url,
                "REDIS_EVENTS_CHANNEL": channel,
                "REDIS_SINGLE_USE_TICKETS": "True",
                "REDIS_TICKET_FAIL_CLOSED": "True",
                "RATE_LIMIT_LOGIN_PER_MINUTE": "2",
                "RATE_LIMIT_READ_PER_MINUTE": "3",
                "RATE_LIMIT_ADMIN_MUTATION_PER_MINUTE": "2",
                "RATE_LIMIT_WEBSOCKET_PER_MINUTE": "100",
            })
            worker_env["REDIS_URL"] = f"{redis_url}{'&' if '?' in redis_url else '?'}client_name=sqms-s12-{test_id[:12]}-worker{index}"
            log_path = os.path.join(os.getcwd(), f"stage8-worker-{index}-{test_id}.log")
            log_handle = open(log_path, "w", encoding="utf-8")
            log_handles.append(log_handle)
            processes.append(subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--host", "127.0.0.1"],
                env=worker_env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                cwd=os.path.dirname(os.path.abspath(__file__)),
            ))

        await wait_for_workers(processes)
        print("[PASS] Both isolated Uvicorn worker processes are healthy.")
        redis_client = aioredis.from_url(redis_url, decode_responses=True)
        await redis_client.ping()
        await wait_for_subscribers(redis_client, redis_db, TEST_CLIENT_NAMES)
        capture_metrics("initial_readiness")
        capture_metrics("before_scenario")

        primary_history = []
        for index, (origin, receiver) in enumerate(((0, 1), (1, 0)), start=1):
            primary_ticket = await issue_ticket(WORKER_URLS[receiver], users[0])
            unrelated_ticket = await issue_ticket(WORKER_URLS[receiver], users[1])
            staff_ticket = await issue_ticket(WORKER_URLS[receiver], users[2])
            async with await connect_ws(WORKER_URLS[receiver], primary_ticket) as customer_ws, \
                    await connect_ws(WORKER_URLS[receiver], unrelated_ticket) as unrelated_ws, \
                    await connect_ws(WORKER_URLS[receiver], staff_ticket) as staff_ws:
                acknowledgements = await asyncio.gather(customer_ws.recv(), unrelated_ws.recv(), staff_ws.recv())
                expected_ids = [users[0].id, users[1].id, users[2].id]
                if [json.loads(message).get("user_id") for message in acknowledgements] != expected_ids:
                    raise AssertionError("WebSocket authentication returned unexpected user identities.")

                order = await create_order(
                    WORKER_URLS[origin], users[0], ids["canteen"], ids["counter"], ids["session"], ids["item"],
                    f"gate16-{test_id}-{index}",
                )
                primary_history.append(order["id"])
                await asyncio.gather(
                    receive_order_event(customer_ws, order, "customer"),
                    receive_order_event(staff_ws, order, "staff"),
                    assert_no_event(unrelated_ws, "unrelated customer"),
                )
                await asyncio.gather(
                    assert_no_event(customer_ws, "customer duplicate channel"),
                    assert_no_event(staff_ws, "staff duplicate channel"),
                )
                print(f"[PASS] Authorized order mutation through worker {origin + 1} reached customer/staff sockets on worker {receiver + 1}, with scope isolation and no duplicate delivery.")
                capture_metrics(f"event_delivery_{index}")

        # Interrupt only the two Pub/Sub clients created by these test workers.
        subscribers = await wait_for_subscribers(redis_client, redis_db, TEST_CLIENT_NAMES)
        if len(subscribers) != 2 or {str(client.get("name")) for client in subscribers} != TEST_CLIENT_NAMES:
            raise RuntimeError("Refusing Pub/Sub interruption: test-owned client identities were not exact.")
        for client in subscribers:
            if await redis_client.client_kill_filter(_id=str(client["id"])) != 1:
                raise AssertionError("Could not isolate and disconnect a test worker's Pub/Sub connection.")
        print("[PASS] Forced Redis subscriber disconnect was applied only to the two isolated test workers.")
        capture_metrics("during_subscriber_interruption")
        await wait_for_subscribers(redis_client, redis_db, TEST_CLIENT_NAMES)
        capture_metrics("after_reconnection")
        print("[PASS] Both workers reconnected and resubscribed to the isolated Redis channel.")
        # Redis exposes the new SUBSCRIBE entry before the application listener
        # finishes marking its manager connected. Allow that final reconnect
        # step to complete before testing ticket consumption (which correctly
        # fails closed while the manager is disconnected).
        await asyncio.sleep(1.0)

        primary_ticket = await issue_ticket(WORKER_URLS[1], users[0])
        unrelated_ticket = await issue_ticket(WORKER_URLS[1], users[1])
        staff_ticket = await issue_ticket(WORKER_URLS[1], users[2])
        async with await connect_ws(WORKER_URLS[1], primary_ticket) as customer_ws, \
                await connect_ws(WORKER_URLS[1], unrelated_ticket) as unrelated_ws, \
                await connect_ws(WORKER_URLS[1], staff_ticket) as staff_ws:
            await asyncio.gather(customer_ws.recv(), unrelated_ws.recv(), staff_ws.recv())
            order = await create_order(
                WORKER_URLS[0], users[0], ids["canteen"], ids["counter"], ids["session"], ids["item"],
                f"gate16-{test_id}-recovered",
            )
            primary_history.append(order["id"])
            await asyncio.gather(
                receive_order_event(customer_ws, order, "customer"),
                receive_order_event(staff_ws, order, "staff"),
                assert_no_event(unrelated_ws, "unrelated customer after Redis reconnect"),
            )
            await asyncio.gather(
                assert_no_event(customer_ws, "reconnected customer duplicate"),
                assert_no_event(staff_ws, "reconnected staff duplicate"),
            )
            print("[PASS] Cross-worker order events recovered after Redis subscriber reconnect.")

        # REST history remains the source of truth after WebSocket reconnect.
        status_code, history = await asyncio.to_thread(
            _request_json,
            f"{WORKER_URLS[1]}/api/v1/orders/me?page=1&size=10",
            "GET",
            {"Authorization": f"Bearer {create_access_token(users[0].id)}"},
            None,
        )
        if status_code != 200 or not set(primary_history).issubset({entry["id"] for entry in history.get("items", [])}):
            raise AssertionError(f"REST order reconciliation did not return committed test orders: {history!r}")
        print("[PASS] REST order history reconciles the committed orders after live reconnect.")

        fresh_ticket = await issue_ticket(WORKER_URLS[0], users[0])
        async with await connect_ws(WORKER_URLS[0], fresh_ticket) as first_ws:
            if json.loads(await first_ws.recv()).get("user_id") != users[0].id:
                raise AssertionError("A fresh WebSocket ticket was not accepted.")
            await expect_ws_rejected(WORKER_URLS[1], fresh_ticket, "Consumed WebSocket ticket replay across workers")
        print("[PASS] Single-use ticket enforcement is shared across both workers.")

        await expect_ws_rejected(WORKER_URLS[0], "invalid-ticket", "Invalid WebSocket ticket")
        expired_ticket = create_websocket_ticket(users[0].id, expires_seconds=-10)
        await expect_ws_rejected(WORKER_URLS[1], expired_ticket, "Expired WebSocket ticket")

        inactive_ticket = await issue_ticket(WORKER_URLS[0], users[1])
        async with session_factory() as db:
            await db.execute(update(User).where(User.id == users[1].id).values(is_active=False))
            await db.commit()
        await expect_ws_rejected(WORKER_URLS[1], inactive_ticket, "Ticket for a deactivated user")
        inactive_ticket_status, _ = await request_ticket(WORKER_URLS[0], users[1])
        if inactive_ticket_status != 401:
            raise AssertionError(f"Inactive account obtained a new WebSocket ticket: HTTP {inactive_ticket_status}.")
        print("[PASS] Inactive users cannot obtain new privileged WebSocket access.")

        # Real post-commit cross-worker assignment revocation and scope retention.
        staff_ticket = await issue_ticket(WORKER_URLS[1], users[2])
        staff_ws = await connect_ws(WORKER_URLS[1], staff_ticket)
        await staff_ws.recv()
        admin_headers = {"Authorization": f"Bearer {create_access_token(ids['super_admin'])}"}
        revoke_status, revoke_response = await asyncio.to_thread(
            _request_json,
            f"{WORKER_URLS[0]}/api/v1/canteens/{ids['canteen']}/staff/{ids['assignment']}",
            "PATCH", admin_headers, {"is_active": False},
        )
        if revoke_status != 200 or revoke_response.get("is_active") is not False:
            raise AssertionError(f"Assignment revocation failed: HTTP {revoke_status} {revoke_response!r}")
        await asyncio.wait_for(staff_ws.wait_closed(), timeout=5)
        if staff_ws.close_code != 1008:
            raise AssertionError(f"Cross-worker socket closed with unexpected code {staff_ws.close_code}.")
        print("[PASS] Post-commit assignment revocation closed the affected socket on the other worker.")

        staff_headers = {"Authorization": f"Bearer {create_access_token(users[2].id)}"}
        denied_status, _ = await asyncio.to_thread(
            _request_json,
            f"{WORKER_URLS[1]}/api/v1/canteens/{ids['canteen']}/counters/{ids['counter']}/sessions?page=1&size=5",
            "GET", staff_headers, None,
        )
        allowed_status, _ = await asyncio.to_thread(
            _request_json,
            f"{WORKER_URLS[1]}/api/v1/canteens/{ids['canteen']}/counters/{ids['counter2']}/sessions?page=1&size=5",
            "GET", staff_headers, None,
        )
        if denied_status != 403 or allowed_status != 200:
            raise AssertionError(f"Revoked/unrelated REST scopes returned {denied_status}/{allowed_status}.")
        print("[PASS] Revoked REST scope is denied while the unrelated active counter assignment remains valid.")

        # A reconnect checks current assignments. Stale staff recipient arrays
        # are reauthorized at the delivery worker immediately before delivery.
        staff_ticket = await issue_ticket(WORKER_URLS[1], users[2])
        async with await connect_ws(WORKER_URLS[1], staff_ticket) as reconnected_staff:
            await reconnected_staff.recv()
            stale_envelope = {
                "event_id": str(uuid.uuid4()), "event_type": "dual.worker.test",
                "recipient_user_ids": [users[2].id],
                "payload": {"type": "revocation.test", "data": {"counter_id": ids["counter"]}},
                "staff_scope": {"canteen_id": ids["canteen"], "counter_id": ids["counter"]},
            }
            await redis_client.publish(channel, json.dumps(stale_envelope))
            await assert_no_event(reconnected_staff, "staff after revoked-scope stale recipient publication")
            valid_envelope = {
                "event_id": str(uuid.uuid4()), "event_type": "dual.worker.test",
                "recipient_user_ids": [users[2].id],
                "payload": {"type": "revocation.test", "data": {"counter_id": ids["counter2"]}},
                "staff_scope": {"canteen_id": ids["canteen"], "counter_id": ids["counter2"]},
            }
            await redis_client.publish(channel, json.dumps(valid_envelope))
            valid_event = json.loads(await asyncio.wait_for(reconnected_staff.recv(), timeout=5))
            if valid_event.get("data", {}).get("counter_id") != ids["counter2"]:
                raise AssertionError("Reconnected staff socket received an incorrectly scoped event.")
        print("[PASS] Stale event scope was rejected and unrelated assignment events remained available.")

        # Use a dedicated active customer with no earlier REST requests so
        # unrelated lifecycle checks cannot consume the deliberately small bucket.
        unrelated_headers = {"Authorization": f"Bearer {create_access_token(users[3].id)}"}
        read_results = []
        for worker in (0, 1, 0, 1):
            code, _, response_headers = await asyncio.to_thread(
                _request_with_headers,
                f"{WORKER_URLS[worker]}/api/v1/orders/me?page=1&size=5",
                "GET", unrelated_headers, None,
            )
            read_results.append((code, response_headers))
        if [code for code, _ in read_results] != [200, 200, 200, 429] or not _has_retry_after(read_results[-1][1]):
            raise AssertionError(f"Cross-worker authenticated-read rate limit failed: {read_results!r}")
        print("[PASS] Shared authenticated-read limit returned HTTP 429 and Retry-After across workers.")

        admin_first, _, _ = await asyncio.to_thread(
            _request_with_headers,
            f"{WORKER_URLS[0]}/api/v1/canteens/{ids['canteen']}/staff/{ids['unrelated_assignment']}",
            "PATCH", admin_headers, {"is_active": False},
        )
        admin_second, _, admin_headers_second = await asyncio.to_thread(
            _request_with_headers,
            f"{WORKER_URLS[1]}/api/v1/canteens/{ids['canteen']}/staff/{ids['unrelated_assignment']}",
            "PATCH", admin_headers, {"is_active": True},
        )
        if admin_first != 200 or admin_second != 429 or not _has_retry_after(admin_headers_second):
            raise AssertionError(f"Shared admin mutation limit failed: {admin_first}/{admin_second}.")
        print("[PASS] Shared administrator mutation limit returned HTTP 429 and Retry-After across workers.")

        login_results = []
        for worker in (0, 1, 0):
            code, headers = await asyncio.to_thread(
                _request_form,
                f"{WORKER_URLS[worker]}/api/v1/auth/login",
                {"username": f"missing-{test_id}@acceptance.test", "password": "wrong-password"},
            )
            login_results.append((code, headers))
        if [code for code, _ in login_results] != [401, 401, 429] or not _has_retry_after(login_results[-1][1]):
            raise AssertionError(f"Shared login account/IP limit failed: {[code for code, _ in login_results]!r}")
        print("[PASS] Shared login account/IP limit returned HTTP 429 and Retry-After across workers.")

        # A status change on one worker must close the affected user's socket on the other worker.
        customer_ticket = await issue_ticket(WORKER_URLS[1], users[0])
        async with await connect_ws(WORKER_URLS[1], customer_ticket) as customer_ws:
            await customer_ws.recv()
            governance_headers = {"Authorization": f"Bearer {create_access_token(ids['governance_admin'])}"}
            status_code, status_response = await asyncio.to_thread(
                _request_json,
                f"{WORKER_URLS[0]}/api/v1/super-admin/users/{users[0].id}/status",
                "PATCH", governance_headers, {"is_active": False},
            )
            if status_code != 200 or status_response.get("is_active") is not False:
                raise AssertionError(f"Account status mutation failed: HTTP {status_code} {status_response!r}")
            await asyncio.wait_for(customer_ws.wait_closed(), timeout=5)
            if customer_ws.close_code != 1008:
                raise AssertionError(f"Privilege-change socket closed with unexpected code {customer_ws.close_code}.")
        after_status, _ = await asyncio.to_thread(
            _request_json,
            f"{WORKER_URLS[1]}/api/v1/orders/me?page=1&size=5",
            "GET", {"Authorization": f"Bearer {create_access_token(users[0].id)}"}, None,
        )
        if after_status != 401:
            raise AssertionError(f"Inactive account REST request was not rejected: HTTP {after_status}.")
        print("[PASS] Cross-worker account deactivation closes its WebSocket and subsequent REST authorization rejects it.")

        capture_metrics("after_connection_cleanup")
        print(json.dumps({"live_redis_status": "pass", "redis_db": redis_db,
                          "test_run_id": test_id, "channel": channel,
                          "client_names": sorted(TEST_CLIENT_NAMES),
                          "initial_memory_bytes": initial_available,
                          "snapshots": METRIC_SNAPSHOTS}, indent=2))
        print("[PASS] Real Redis multi-process order, auth, audience, revocation, rate limits, reconnect, and recovery checks passed.")
        return True
    finally:
        guard_stop.set()
        guard_task.cancel()
        try:
            await guard_task
        except asyncio.CancelledError:
            pass
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
        for handle in log_handles:
            handle.close()
        if redis_client is not None:
            await redis_client.aclose()

        if ids:
            async with session_factory() as db:
                user_ids = [user.id for user in users] + [ids["super_admin"], ids["governance_admin"]]
                order_ids = select(Order.id).where(Order.user_id.in_(user_ids))
                await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
                await db.execute(delete(Order).where(Order.user_id.in_(user_ids)))
                await db.execute(delete(CanteenStaff).where(CanteenStaff.user_id.in_(user_ids)))
                await db.execute(delete(ServiceSession).where(ServiceSession.id == ids["session"]))
                await db.execute(delete(MenuItem).where(MenuItem.id == ids["item"]))
                await db.execute(delete(Category).where(Category.id == ids["category"]))
                await db.execute(delete(Counter).where(Counter.id == ids["counter"]))
                await db.execute(delete(Counter).where(Counter.id == ids["counter2"]))
                await db.execute(delete(Canteen).where(Canteen.id == ids["canteen"]))
                await db.execute(delete(AuditLog).where(AuditLog.actor_user_id.in_(user_ids)))
                await db.execute(delete(User).where(User.id.in_(user_ids)))
                await db.commit()
        await engine.dispose()


if __name__ == "__main__":
    try:
        succeeded = asyncio.run(run_multi_worker_verification())
    except Exception as exc:
        logger.exception("Multi-worker verification failed: %s", exc)
        sys.exit(1)
    if not succeeded:
        sys.exit(2)
