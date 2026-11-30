"""Real two-worker Redis Pub/Sub and WebSocket isolation verification.

This optional integration check must run against a dedicated `sqms_test_*` DB
and a loopback Redis endpoint on a non-default test port. It never drops a DB
schema or changes PostgreSQL data outside two uniquely named temporary users.
"""

import asyncio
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
from urllib.parse import urlparse

import redis.asyncio as aioredis
import websockets
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from websockets.exceptions import ConnectionClosedError, InvalidStatus

from app.core.config import settings
from app.core.security import create_access_token, get_password_hash_sync
from app.models.enums import UserRole
from app.models.user import User

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("stage8_multi_worker_verification")

WORKER1_PORT = 8101
WORKER2_PORT = 8102
WORKER_URLS = [f"http://127.0.0.1:{WORKER1_PORT}", f"http://127.0.0.1:{WORKER2_PORT}"]


def validate_isolated_targets(database_url: str, redis_url: str) -> tuple[str, int, int]:
    db_name = make_url(database_url).database or ""
    redis_target = urlparse(redis_url)
    redis_host = (redis_target.hostname or "").lower()
    redis_port = redis_target.port or 6379
    redis_db = int((redis_target.path or "/0").lstrip("/") or "0")

    if not db_name.startswith("sqms_test_"):
        raise RuntimeError("Refusing multi-worker verification: DATABASE_URL must target a sqms_test_* database.")
    if redis_host not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError("Refusing multi-worker verification: Redis must bind to loopback.")
    if redis_port == 6379:
        raise RuntimeError("Refusing the default Redis port; use a dedicated non-default test listener.")
    if redis_db == 0:
        raise RuntimeError("Refusing Redis database 0; use a dedicated logical test database.")
    return redis_host, redis_port, redis_db


def port_is_available(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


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


async def issue_ticket(base_url: str, user: User) -> str:
    token = create_access_token(user.id)

    def request_ticket() -> str:
        request = urllib.request.Request(
            f"{base_url}/api/v1/ws/ticket",
            headers={"Authorization": f"Bearer {token}"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=5.0) as response:
            return json.loads(response.read().decode("utf-8"))["ticket"]

    return await asyncio.to_thread(request_ticket)


async def connect_ws(base_url: str, ticket: str):
    ws_url = base_url.replace("http://", "ws://") + f"/ws?ticket={ticket}"
    return await websockets.connect(ws_url, open_timeout=5.0, close_timeout=2.0)


async def receive_event(ws, expected: dict) -> None:
    payload = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
    if payload != expected:
        raise AssertionError(f"Unexpected WebSocket payload: {payload!r}")


async def assert_no_event(ws, timeout: float = 0.6) -> None:
    try:
        await asyncio.wait_for(ws.recv(), timeout=timeout)
    except asyncio.TimeoutError:
        return
    raise AssertionError("An unrelated WebSocket user received a scoped event.")


async def run_multi_worker_verification() -> bool:
    print("=" * 70)
    print("STAGE 8.5: REAL MULTI-WORKER REDIS / WEBSOCKET VERIFICATION")
    print("=" * 70)

    redis_url = os.environ.get("REDIS_URL", settings.REDIS_URL)
    redis_host, redis_port, redis_db = validate_isolated_targets(settings.DATABASE_URL, redis_url)
    if not port_is_available(redis_port, redis_host):
        print(f"[BLOCKED] Dedicated Redis listener {redis_host}:{redis_port} is unavailable.")
        return False
    if port_is_available(WORKER1_PORT) or port_is_available(WORKER2_PORT):
        raise RuntimeError("Refusing to start workers because a test port is already occupied.")

    engine = create_async_engine(settings.DATABASE_URL)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    test_id = uuid.uuid4().hex
    channel = f"sqms:test:multi-worker:{test_id}"
    users: list[User] = []
    processes: list[subprocess.Popen] = []
    log_handles = []

    try:
        async with session_factory() as db:
            for suffix in ("primary", "unrelated"):
                user = User(
                    email=f"stage8-multi-{test_id}-{suffix}@acceptance.test",
                    hashed_password=get_password_hash_sync(uuid.uuid4().hex),
                    full_name=f"Stage 8 Multiworker {suffix}",
                    role=UserRole.CUSTOMER,
                    is_active=True,
                )
                db.add(user)
                users.append(user)
            await db.commit()
            for user in users:
                await db.refresh(user)

        worker_env = os.environ.copy()
        worker_env.update({
            "DATABASE_URL": settings.DATABASE_URL,
            "DEBUG": "False",
            "REDIS_URL": redis_url,
            "REDIS_EVENTS_CHANNEL": channel,
            "REDIS_SINGLE_USE_TICKETS": "True",
            "REDIS_TICKET_FAIL_CLOSED": "True",
        })
        for index, port in enumerate((WORKER1_PORT, WORKER2_PORT), start=1):
            log_path = os.path.join(os.getcwd(), f"stage8-worker-{index}-{test_id}.log")
            log_handle = open(log_path, "w", encoding="utf-8")
            log_handles.append(log_handle)
            processes.append(subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--host", "127.0.0.1"],
                env=worker_env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
            ))

        await wait_for_workers(processes)
        print("[PASS] Both isolated Uvicorn worker processes are healthy.")

        primary_ticket_1, primary_ticket_2, unrelated_ticket = await asyncio.gather(
            issue_ticket(WORKER_URLS[0], users[0]),
            issue_ticket(WORKER_URLS[1], users[0]),
            issue_ticket(WORKER_URLS[1], users[1]),
        )
        async with connect_ws(WORKER_URLS[0], primary_ticket_1) as primary_ws_1, \
                connect_ws(WORKER_URLS[1], primary_ticket_2) as primary_ws_2, \
                connect_ws(WORKER_URLS[1], unrelated_ticket) as unrelated_ws:
            ack1, ack2, ack3 = await asyncio.gather(primary_ws_1.recv(), primary_ws_2.recv(), unrelated_ws.recv())
            expected_user_id = users[0].id
            if json.loads(ack1).get("user_id") != expected_user_id or json.loads(ack2).get("user_id") != expected_user_id:
                raise AssertionError("The primary user did not authenticate on both worker processes.")
            if json.loads(ack3).get("user_id") != users[1].id:
                raise AssertionError("The unrelated user did not authenticate on its worker process.")
            print("[PASS] Authenticated WebSockets connect to distinct worker processes.")

            expected_event = {"type": "dual.worker.test", "test_id": test_id}
            envelope = {
                "event_id": str(uuid.uuid4()),
                "event_type": "dual.worker.test",
                "recipient_user_ids": [expected_user_id],
                "payload": expected_event,
                "timestamp": time.time(),
            }
            redis_client = aioredis.from_url(redis_url, decode_responses=True)
            try:
                await redis_client.publish(channel, json.dumps(envelope))
            finally:
                await redis_client.aclose()

            await asyncio.gather(
                receive_event(primary_ws_1, expected_event),
                receive_event(primary_ws_2, expected_event),
                assert_no_event(unrelated_ws),
            )
            print("[PASS] Redis Pub/Sub fans out across both workers and preserves recipient isolation.")

        replay_ticket = await issue_ticket(WORKER_URLS[0], users[0])
        async with await connect_ws(WORKER_URLS[0], replay_ticket) as first_ws:
            if json.loads(await first_ws.recv()).get("user_id") != users[0].id:
                raise AssertionError("Fresh WebSocket ticket was not accepted.")
            try:
                replay_ws = await connect_ws(WORKER_URLS[1], replay_ticket)
            except (InvalidStatus, ConnectionClosedError):
                print("[PASS] A consumed WebSocket ticket cannot be replayed across workers.")
            else:
                await replay_ws.close()
                raise AssertionError("A consumed WebSocket ticket was accepted by the other worker.")

        print("[PASS] Real cross-process Redis/WebSocket delivery, scoping and ticket replay checks passed.")
        return True
    finally:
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

        async with session_factory() as db:
            for user in users:
                persisted = await db.scalar(select(User).where(User.id == user.id))
                if persisted is not None:
                    await db.delete(persisted)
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
