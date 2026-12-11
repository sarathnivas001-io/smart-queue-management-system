"""Bounded two-process metrics smoke; no app-data mutation or public listening socket."""

from __future__ import annotations

import json
import os
import asyncio
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from sqlalchemy.engine import make_url
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

os.environ.setdefault("DEBUG", "false")
from app.core.config import settings
from app.observability.process import _windows_memory


TEST_DATABASE = os.environ.get("SQMS_TEST_DATABASE", "")
TEST_REDIS_URL = os.environ.get("SQMS_TEST_REDIS_URL", "")
PORTS = tuple(int(value) for value in os.environ.get("SQMS_TEST_MULTIPROCESS_PORTS", "18120,18121").split(","))
PROTECTED_DATABASES = {"sqms_local", "sqms_test_qa_20261201", "sqms_test_stage12_1_20261203_f84b"}
PROTECTED_DATABASE_PREFIXES = (
    "sqms_test_qa_", "sqms_test_stage12_1_", "sqms_test_stage114_",
    "sqms_test_codex_", "sqms_test_perf_", "sqms_test_stage12_2_",
)
MIN_AVAILABLE_MEMORY_BYTES = 2 * 1024**3


def request(url: str) -> tuple[int, str, str]:
    with urlopen(url, timeout=2) as response:
        return response.status, response.headers.get("Content-Type", ""), response.read().decode()


def root_counter(exposition: str) -> float:
    for line in exposition.splitlines():
        if line.startswith("sqms_http_requests_total{") and 'route="/"' in line:
            try:
                return float(line.rsplit(" ", 1)[1])
            except (IndexError, ValueError):
                return 0.0
    return 0.0


def run() -> None:
    if len(PORTS) != 2 or len(set(PORTS)) != 2 or any(port <= 1024 or port == 8000 for port in PORTS):
        raise SystemExit("Refusing: SQMS_TEST_MULTIPROCESS_PORTS must contain two unique non-default ports.")
    if (not TEST_DATABASE.startswith("sqms_test_") or TEST_DATABASE in PROTECTED_DATABASES
            or TEST_DATABASE.startswith(PROTECTED_DATABASE_PREFIXES)):
        raise SystemExit("Refusing: SQMS_TEST_DATABASE must name an unprotected disposable sqms_test_* database.")
    if not TEST_REDIS_URL:
        raise SystemExit("Refusing: SQMS_TEST_REDIS_URL must explicitly select isolated Redis.")
    test_redis = make_url(TEST_REDIS_URL)
    if (test_redis.host not in {"localhost", "127.0.0.1", "::1"}
            or not test_redis.database or int(test_redis.database) == 0 or test_redis.username or test_redis.password):
        raise SystemExit("Refusing: SQMS_TEST_REDIS_URL must use credential-free loopback Redis on a non-default DB above 0.")
    available = _windows_memory()[1] or 0
    if available < MIN_AVAILABLE_MEMORY_BYTES:
        print(json.dumps({"status": "environment-limited", "reason": "below 2 GiB memory guard", "available_bytes": available}))
        return

    for port in PORTS:
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError as exc:
                print(json.dumps({"status": "environment-limited", "reason": "test port unavailable", "port": port, "error": type(exc).__name__}))
                return

    base_url = make_url(settings.DATABASE_URL)
    if base_url.host not in {"localhost", "127.0.0.1", "::1"}:
        raise SystemExit("Refusing: multi-process smoke must use loopback PostgreSQL configuration.")
    if base_url.database != TEST_DATABASE:
        raise SystemExit("Refusing: DATABASE_URL must exactly target SQMS_TEST_DATABASE.")

    async def verify_database_target() -> None:
        engine = create_async_engine(settings.DATABASE_URL, pool_size=1, max_overflow=0)
        try:
            async with engine.connect() as connection:
                actual = (await connection.execute(text("SELECT current_database()"))).scalar_one()
            if actual != TEST_DATABASE:
                raise SystemExit("Refusing: connected PostgreSQL database differs from SQMS_TEST_DATABASE.")
        finally:
            await engine.dispose()

    asyncio.run(verify_database_target())

    environment = os.environ.copy()
    environment.update({
        "DATABASE_URL": base_url.set(database=TEST_DATABASE).render_as_string(hide_password=False),
        "REDIS_URL": TEST_REDIS_URL,
        "METRICS_ENABLED": "true",
        "METRICS_COLLECTION_ENABLED": "true",
        "METRICS_ALLOWED_NETWORKS": '["127.0.0.1/32"]',
        "RATE_LIMIT_ENABLED": "true",
        "RATE_LIMIT_KEY_PREFIX": "sqms:stage12_1:multiprocess",
        "RESOURCE_METRICS_ENABLED": "true",
        "STRUCTURED_LOGGING": "false",
        "DEBUG": "false",
    })

    children: list[subprocess.Popen] = []
    try:
        for port in PORTS:
            children.append(subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                 "--port", str(port), "--workers", "1", "--log-level", "warning"],
                cwd=Path(__file__).resolve().parent,
                env=environment,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ))

        deadline = time.monotonic() + 18
        live = {}
        while time.monotonic() < deadline and len(live) != len(PORTS):
            for port, process in zip(PORTS, children):
                if port in live:
                    continue
                if process.poll() is not None:
                    raise RuntimeError(f"Backend process exited during startup (port {port}, exit {process.returncode}).")
                try:
                    status, _content_type, _body = request(f"http://127.0.0.1:{port}/health/live")
                    if status == 200:
                        live[port] = True
                except (URLError, TimeoutError, OSError):
                    pass
            if len(live) != len(PORTS):
                time.sleep(0.2)
        if len(live) != len(PORTS):
            raise TimeoutError("Both process-local health endpoints did not become ready within 18 seconds.")

        status, _content_type, _body = request(f"http://127.0.0.1:{PORTS[0]}/")
        if status != 200:
            raise AssertionError("Primary process root request did not return HTTP 200.")
        scrape_a = request(f"http://127.0.0.1:{PORTS[0]}/metrics")
        scrape_b = request(f"http://127.0.0.1:{PORTS[1]}/metrics")
        if not scrape_a[1].startswith("text/plain;") or not scrape_b[1].startswith("text/plain;"):
            raise AssertionError("A process endpoint did not return Prometheus text exposition.")
        count_a, count_b = root_counter(scrape_a[2]), root_counter(scrape_b[2])
        if count_a != 1.0 or count_b != 0.0:
            raise AssertionError(f"Metric registries are not process-local: root counters were {count_a} and {count_b}.")

        print(json.dumps({
            "status": "pass",
            "process_ids": [child.pid for child in children],
            "scrape_targets": [f"127.0.0.1:{port}" for port in PORTS],
            "root_counter_process_a": count_a,
            "root_counter_process_b": count_b,
            "metrics_content_types": [scrape_a[1], scrape_b[1]],
            "available_memory_before_bytes": available,
            "redis_verification": "isolated SQMS_TEST_REDIS_URL supplied to both processes; connectivity is not asserted by this process-local metrics smoke",
            "database_verification": "read-only current_database identity verified before launch; no database reads or writes by the smoke endpoints",
        }, indent=2))
    finally:
        for process in children:
            if process.poll() is None:
                process.terminate()
        for process in children:
            if process.poll() is None:
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)


if __name__ == "__main__":
    run()
