"""Run only the approved Stage 11.2 final gap-closure checks."""

from __future__ import annotations

import asyncio
from collections import Counter
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
PERF = ROOT / "performance"
LOCAL = PERF / ".local"
RESULTS = PERF / "results" / "stage_11_2"
PY_BACKEND = BACKEND / "venv" / "Scripts" / "python.exe"
PY_PERF = PERF / ".venv" / "Scripts" / "python.exe"
HOST, PORT = "127.0.0.1", 18112
BASE = f"http://{HOST}:{PORT}"
DB = "sqms_test_perf_20261202"
REDIS = "redis://127.0.0.1:6381/0"
sys.path[:0] = [str(PERF), str(BACKEND), str(PERF / ".venv" / "Lib" / "site-packages"), str(Path(__file__).parent)]

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.engine import make_url
from redis import Redis
from run_baselines import read_environment, stop_process, wait_ready
from monitor import ResourceMonitor
import runner as stage_runner
from runner import database_identity, run_integrity, run_sustained


def http(method: str, path: str, *, body=None, token=None, headers=None):
    data = body
    actual_headers = dict(headers or {})
    if isinstance(body, dict):
        data = json.dumps(body).encode()
        actual_headers["Content-Type"] = "application/json"
    if token:
        actual_headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=data, headers=actual_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            parsed = json.loads(raw) if raw else None
        except ValueError:
            parsed = None
        return exc.code, parsed


async def closed_session_contract(env: dict[str, str], fixtures: dict, run_dir: Path) -> dict:
    customer = fixtures["users"]["customer"][22]
    auth_status, auth = http("POST", "/api/v1/auth/login", body=urllib.parse.urlencode(
        {"username": customer["email"], "password": customer["password"]}).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    if auth_status != 200 or not auth or not auth.get("access_token"):
        raise RuntimeError(f"prepared fixture authentication failed with HTTP {auth_status}")
    token = auth["access_token"]
    engine = create_async_engine(env["DATABASE_URL"], connect_args={"timeout": 10}, pool_size=1, max_overflow=0)
    async def snapshot():
        async with engine.connect() as db:
            row = (await db.execute(text("""
                SELECT (SELECT COUNT(*) FROM orders) AS orders,
                       (SELECT COUNT(*) FROM order_items) AS items,
                       (SELECT last_token_number FROM service_sessions WHERE id=31) AS token31,
                       (SELECT last_token_number FROM service_sessions WHERE id=32) AS token32,
                       (SELECT COUNT(*) FROM orders WHERE idempotency_key=:key) AS replay_count,
                       (SELECT COALESCE(MIN(id),0) FROM orders WHERE idempotency_key=:key) AS replay_order
            """), {"key": "s112-replay-close-1b3b7763893f49bdb247020f7267e8d6"})).mappings().one()
            return dict(row)
    before = await snapshot()
    canteen = fixtures["canteen_id"]
    closure = fixtures["stage_11_2"]["counters"]["closure-wins"]
    replay = fixtures["stage_11_2"]["counters"]["closure-replay"]
    def order_path(counter, session):
        return f"/api/v1/canteens/{canteen}/counters/{counter}/sessions/{session}/orders"
    payload_closed = {"items": [{"menu_item_id": closure["item_id"], "quantity": 1,
                                   "confirmed_unit_price": closure["price"]}]}
    checks = {}
    checks["closed_existing_session"] = http("POST", order_path(closure["id"], closure["session_id"]),
        body=payload_closed, token=token, headers={"Idempotency-Key": f"s112-contract-closed-{time.time_ns()}"})[0]
    checks["nonexistent_session"] = http("POST", order_path(closure["id"], 999999), body=payload_closed,
        token=token, headers={"Idempotency-Key": f"s112-contract-missing-{time.time_ns()}"})[0]
    checks["counter_session_mismatch"] = http("POST", order_path(closure["id"], replay["session_id"]),
        body={"items": [{"menu_item_id": replay["item_id"], "quantity": 1, "confirmed_unit_price": replay["price"]}]},
        token=token, headers={"Idempotency-Key": f"s112-contract-scope-{time.time_ns()}"})[0]
    checks["inaccessible_canteen_counter"] = http("POST", f"/api/v1/canteens/999999/counters/{closure['id']}/sessions/{closure['session_id']}/orders",
        body=payload_closed, token=token, headers={"Idempotency-Key": f"s112-contract-resource-{time.time_ns()}"})[0]
    checks["unauthenticated"] = http("POST", order_path(closure["id"], closure["session_id"]),
        body=payload_closed, headers={"Idempotency-Key": f"s112-contract-unauth-{time.time_ns()}"})[0]
    replay_payload = {"items": [{"menu_item_id": replay["item_id"], "quantity": 1,
                                  "confirmed_unit_price": replay["price"]}]}
    replay_status, replay_body = http("POST", order_path(replay["id"], replay["session_id"]),
        body=replay_payload, token=token,
        headers={"Idempotency-Key": "s112-replay-close-1b3b7763893f49bdb247020f7267e8d6"})
    checks["closed_session_idempotent_replay"] = replay_status
    checks["replayed_order_id"] = replay_body.get("id") if isinstance(replay_body, dict) else None
    after = await snapshot()
    await engine.dispose()
    expected = {"closed_existing_session": 409, "nonexistent_session": 404,
                "counter_session_mismatch": 400, "inaccessible_canteen_counter": 404,
                "unauthenticated": 401, "closed_session_idempotent_replay": 200,
                "replayed_order_id": 2413}
    result = {"checks": checks, "expected": expected, "before": before, "after": after,
              "no_database_mutation": before == after,
              "passed": checks == expected and before == after}
    (run_dir / "closed-session-contract.json").write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
    if not result["passed"]:
        raise RuntimeError("closed-session API contract regression failed; see closed-session-contract.json")
    return result


async def authenticate_customers(fixtures: dict, count: int, offset: int, path: Path,
                                monitor: ResourceMonitor | None = None) -> dict:
    from http_client import request
    tokens = {}
    customers = fixtures["users"]["customer"][offset:offset + count]
    if len(customers) != count:
        raise RuntimeError("prepared fixture account range is shorter than the requested workload")
    semaphore = asyncio.Semaphore(8)
    active = 0
    max_active = 0
    statuses: Counter[str] = Counter()
    started = time.perf_counter()
    async def login(position, item):
        nonlocal active, max_active
        source_ip = f"127.0.0.{2 + (offset + position) % 253}"
        async with semaphore:
            if monitor and monitor.unsafe_reasons:
                return None, None, "RESOURCE_GUARD"
            active += 1
            max_active = max(max_active, active)
            try:
                response = await request(HOST, PORT, "POST", "/api/v1/auth/login",
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    body=urllib.parse.urlencode({"username": item["email"], "password": item["password"]}).encode(),
                    ip=source_ip, timeout=30)
            finally:
                active -= 1
        payload = response.get("body")
        status = response.get("status")
        statuses[str(status) if status is not None else "NETWORK_ERROR"] += 1
        if status != 200 or not isinstance(payload, dict) or not payload.get("access_token"):
            return None, None, str(status) if status is not None else "NETWORK_ERROR"
        return str(item["id"]), payload["access_token"], None
    responses = await asyncio.gather(*(login(i, item) for i, item in enumerate(customers)))
    failures = [status for _, _, status in responses if status is not None]
    if failures:
        raise RuntimeError(f"prepared fixture authentication failed for {len(failures)} accounts; HTTP statuses={failures[:12]}")
    for identifier, token, _ in responses:
        tokens[identifier] = token
    path.write_text(json.dumps(tokens), encoding="utf-8")
    return {"requested_users": count, "authenticated_users": len(tokens),
            "http_status_distribution": dict(statuses), "configured_concurrency_limit": 8,
            "observed_max_concurrent_logins": max_active,
            "duration_seconds": round(time.perf_counter() - started, 3),
            "source_ip_range": "127.0.0.2-127.0.0.254"}


async def main() -> int:
    global PORT, BASE
    run_id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-gap-closure")
    run_dir = RESULTS / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    fixtures_path = LOCAL / "stage11_2_fixtures.json"
    if not fixtures_path.is_file():
        raise RuntimeError("prepared Stage 11.2 fixture manifest not found")
    fixtures = json.loads(fixtures_path.read_text(encoding="utf-8"))
    if fixtures.get("database") != DB:
        raise RuntimeError("fixture database does not match the approved isolated target")
    env = read_environment(DB)
    database_url = make_url(env["DATABASE_URL"])
    if database_url.host in {"localhost", "::1"}:
        # Keep this change process-local and avoid Windows localhost IPv4/IPv6 resolution ambiguity.
        env["DATABASE_URL"] = database_url.set(host="127.0.0.1").render_as_string(hide_password=False)
    env.update({"SQMS_PERF_REDIS_URL": REDIS, "REDIS_URL": REDIS, "RATE_LIMIT_ENABLED": "True",
                "SQMS_PERF_DATABASE": DB, "SQMS_PERF_BASE_URL": BASE,
                "SQMS_PERF_RESULTS_DIR": str(run_dir), "SQMS_PERF_FIXTURE_FILE": str(fixtures_path)})
    db_id = await database_identity(env["DATABASE_URL"])
    client = Redis.from_url(REDIS, socket_connect_timeout=1, socket_timeout=1)
    if db_id["database"] != DB or not client.ping():
        raise RuntimeError("isolated PostgreSQL identity or Redis PING failed; refusing workload")
    os.environ.update({key: env[key] for key in ("DATABASE_URL", "REDIS_URL", "RATE_LIMIT_ENABLED", "DEBUG", "ENVIRONMENT")})
    from app.core.config import settings
    if not settings.RATE_LIMIT_ENABLED or settings.REDIS_URL != REDIS or make_url(settings.DATABASE_URL).database != DB:
        raise RuntimeError("backend runtime settings mismatch")
    import psutil
    vm = psutil.virtual_memory()
    preflight = {"database": db_id, "redis": REDIS, "redis_ping": "PONG",
        "rate_limit_enabled": bool(settings.RATE_LIMIT_ENABLED), "host_total_bytes": vm.total,
        "host_available_bytes": vm.available, "host_memory_used_percent": vm.percent,
        "500_user_headroom_gate_passed": vm.available >= 2 * 1024**3 and vm.percent < 90}
    (run_dir / "preflight.json").write_text(json.dumps(preflight, indent=2) + "\n", encoding="utf-8")
    if not (ROOT / "backend" / "venv" / "Scripts" / "python.exe").is_file():
        raise RuntimeError("backend runtime not found")
    from runner import port_available
    selected_port = next((candidate for candidate in range(18111, 18131)
        if port_available(HOST, candidate)), None)
    if selected_port is None:
        raise RuntimeError("no free task loopback API port found in 18111-18130")
    PORT = selected_port
    BASE = f"http://{HOST}:{PORT}"
    stage_runner.API_PORT = PORT
    env["SQMS_PERF_BASE_URL"] = BASE
    monitor_engine = create_async_engine(env["DATABASE_URL"], connect_args={"timeout": 3}, pool_size=2, max_overflow=0)
    monitor = ResourceMonitor(monitor_engine, REDIS, run_dir)
    monitor_meta = await monitor.initialize()
    api_log_path = LOCAL / f"{run_id}-api.log"
    api_log = api_log_path.open("ab")
    api = None
    load_runs = []
    token_path: Path | None = None
    token_file: Path | None = None
    try:
        api = subprocess.Popen([str(PY_BACKEND), "-m", "uvicorn", "app.main:app", "--host", HOST,
            "--port", str(PORT), "--workers", "1"], cwd=BACKEND, env=env, stdout=api_log,
            stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        monitor.set_api_pid(api.pid)
        wait_ready(BASE, api, env)
        try:
            contract = await closed_session_contract(env, fixtures, run_dir)
        except Exception as exc:
            contract = {"passed": False, "error_type": type(exc).__name__, "message": str(exc)}
        if contract.get("passed"):
            await monitor.start()
        manifest = {"run_id": run_id, "database": db_id, "redis_endpoint": REDIS,
            "redis_ping": "PONG", "rate_limit_enabled": True, "api_root_pid": api.pid,
            "host_preflight": preflight, "monitoring": monitor_meta,
            "closed_session_contract": contract, "load_tests": []}
        import redis as redis_package
        from redis.asyncio import Redis as AsyncRedis
        pool_probe = AsyncRedis.from_url(REDIS, socket_connect_timeout=2, socket_timeout=2)
        try:
            pool_max = pool_probe.connection_pool.max_connections
        finally:
            await pool_probe.aclose()
        pool_diagnostic = {"redis_py_version": redis_package.__version__,
            "redis_pool_max_connections": pool_max, "configured_by_application": "redis.asyncio.from_url; no max_connections override",
            "application_socket_timeout_seconds": 2, "application_connect_timeout_seconds": 2,
            "shared_single_client": "RedisManager.client shared by request handlers; redis-py execute_command releases command connections in finally after eval",
            "configured_rate_limits": {"login_per_minute": settings.RATE_LIMIT_LOGIN_PER_MINUTE,
                "order_per_minute_per_user": settings.RATE_LIMIT_ORDER_PER_MINUTE,
                "window_seconds": settings.RATE_LIMIT_WINDOW_SECONDS},
            "endpoint_ping": "PONG from Windows synchronous redis-py probe; the task API's authenticated preflight request additionally verifies its own async rate-limit command path",
            "prior_503_root_cause": "500 simultaneous login preparations exceeded Redis-py 8.2.0 default 100-connection pool; MaxConnectionsError caused the existing rate limiter to fail closed with HTTP 503",
            "updated_fixture_auth_concurrency": 8, "rate_limit_enabled": bool(settings.RATE_LIMIT_ENABLED)}
        (run_dir / "redis-pool-diagnostic.json").write_text(json.dumps(pool_diagnostic, indent=2) + "\n", encoding="utf-8")
        manifest["redis_pool_diagnostic"] = pool_diagnostic
        (run_dir / "gap-closure-manifest.json").write_text(json.dumps(manifest, indent=2, default=str) + "\n", encoding="utf-8")

        small_ok = False
        if contract.get("passed"):
            small_offset, small_users = 810, 10
            token_file = LOCAL / f"{run_id}-small-tokens.json"
            try:
                small_auth = await authenticate_customers(fixtures, small_users, small_offset, token_file, monitor)
                manifest["small_preflight_authentication"] = small_auth
                env["SQMS_PERF_TOKEN_FILE"] = str(token_file)
                monitor.set_phase("sustained-preflight")
                small = await run_sustained(small_users, run_id, env, monitor,
                    steady_seconds=12, spawn_rate=5, user_offset=small_offset)
                load_runs.append(small)
                small_rec = small.get("lifecycle_reconciliation", {})
                small_ok = (small.get("valid") and small_auth.get("authenticated_users") == small_users
                    and small_auth.get("http_status_distribution") == {"200": small_users}
                    and small_rec.get("started") == small_users and small_rec.get("responses") == small_users
                    and small_rec.get("pending_or_cancelled") == 0 and small_rec.get("transport_errors") == 0
                    and small_rec.get("postgres_committed_unique_orders") == small_users
                    and small_rec.get("committed_201_responses") == small_users)
                if not small_ok:
                    manifest["stop_reason"] = "small preflight workload failed lifecycle, HTTP, or commit reconciliation"
            except Exception as exc:
                manifest["stop_reason"] = f"small preflight failed: {type(exc).__name__}: {exc}"
            finally:
                if token_file:
                    token_file.unlink(missing_ok=True)
                    token_file = None
        else:
            manifest["stop_reason"] = "closed-session contract regression did not pass; workload escalation stopped"
        manifest["load_tests"] = load_runs
        (run_dir / "gap-closure-manifest.json").write_text(json.dumps(manifest, indent=2, default=str) + "\n", encoding="utf-8")

        if small_ok and not monitor.unsafe_reasons:
            vm = psutil.virtual_memory()
            if vm.available < 2 * 1024**3 or vm.percent >= 90:
                manifest["500_user_outcome"] = {"status": "deferred", "reason": "insufficient host headroom after the small preflight"}
            else:
                offset, users = 350, 500
                monitor.set_phase("fixture-authentication-500")
                token_file = LOCAL / f"{run_id}-500-tokens.json"
                try:
                    auth500 = await authenticate_customers(fixtures, users, offset, token_file, monitor)
                    if auth500.get("authenticated_users") != users or auth500.get("http_status_distribution") != {"200": users}:
                        raise RuntimeError("fixture authentication did not reach 500/500 HTTP 200")
                    manifest["500_user_authentication"] = auth500
                    (run_dir / "500-user-authentication.json").write_text(json.dumps(auth500, indent=2) + "\n", encoding="utf-8")
                    vm_after_auth = psutil.virtual_memory()
                    manifest["post_authentication_headroom"] = {"available_bytes": vm_after_auth.available,
                        "memory_used_percent": vm_after_auth.percent,
                        "passed": vm_after_auth.available >= 2 * 1024**3 and vm_after_auth.percent < 90
                                  and not monitor.unsafe_reasons}
                    if not manifest["post_authentication_headroom"]["passed"]:
                        manifest["500_user_outcome"] = {"status": "deferred", "reason": "host resource guard/headroom after fixture authentication"}
                    else:
                        env["SQMS_PERF_TOKEN_FILE"] = str(token_file)
                        monitor.set_phase("sustained-500")
                        large = await run_sustained(users, run_id, env, monitor, steady_seconds=120,
                            spawn_rate=5, user_offset=offset)
                        load_runs.append(large)
                        rec = large.get("lifecycle_reconciliation", {})
                        completed = (large.get("valid") and large.get("peak_concurrent_users") == 500
                            and large.get("actual_steady_state_seconds", 0) >= 120
                            and rec.get("started") == rec.get("responses") and rec.get("pending_or_cancelled") == 0
                            and rec.get("transport_errors") == 0 and rec.get("committed_201_responses") == rec.get("postgres_committed_unique_orders"))
                        manifest["500_user_outcome"] = {"status": "completed" if completed else "incomplete_or_failed",
                            "result": large}
                        if not completed:
                            manifest["stop_reason"] = "500-user acceptance conditions were not met; no further escalation"
                except Exception as exc:
                    manifest["500_user_outcome"] = {"status": "authentication_or_preflight_failed",
                        "error_type": type(exc).__name__, "message": str(exc),
                        "locust_order_workload_started": False}
                    manifest["stop_reason"] = "500-user fixture authentication/preflight failed; escalation stopped"
                finally:
                    if token_file:
                        token_file.unlink(missing_ok=True)
                        token_file = None
        elif small_ok:
            manifest["500_user_outcome"] = {"status": "deferred", "reason": "resource guard fired during preflight"}
        else:
            manifest["500_user_outcome"] = {"status": "not_started", "reason": manifest.get("stop_reason")}

        manifest["load_tests"] = load_runs
        manifest["resource_monitoring"] = await monitor.stop()
        manifest["final_integrity"] = await run_integrity(env, run_id, "gap-closure-final")
        large_result = next((item for item in load_runs if item.get("peak_concurrent_users") == 500), {})
        large_rec = large_result.get("lifecycle_reconciliation", {})
        manifest["full_regression"] = "pending; run only after 500-user acceptance conditions pass"
        manifest["stage_11_2_acceptance"] = bool(contract.get("passed") and small_ok
            and manifest.get("500_user_outcome", {}).get("status") == "completed"
            and manifest["final_integrity"].get("valid"))
        (run_dir / "gap-closure-manifest.json").write_text(json.dumps(manifest, indent=2, default=str) + "\n", encoding="utf-8")
        print(json.dumps({"run_id": run_id, "contract_passed": contract.get("passed"),
            "load_tests": [{k: x.get(k) for k in ("name", "actual_ramp_up_seconds", "actual_steady_state_seconds", "peak_concurrent_users", "locust_exit_code", "lifecycle_reconciliation", "valid")} for x in load_runs],
            "500_user_outcome": manifest.get("500_user_outcome"),
            "resource_monitoring": manifest.get("resource_monitoring"),
            "final_integrity_valid": manifest["final_integrity"].get("valid"),
            "stage_11_2_acceptance_pending_full_regression": manifest["stage_11_2_acceptance"]}, indent=2))
        return 0 if manifest["stage_11_2_acceptance"] else 1
    finally:
        if token_file:
            token_file.unlink(missing_ok=True)
        if not monitor.stop_event.is_set():
            await monitor.stop()
        if api is not None:
            stop_process(api)
        api_log.close()
        await monitor_engine.dispose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
