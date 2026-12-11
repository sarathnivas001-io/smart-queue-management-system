"""Guarded Stage 11.2 execution using the Stage 11.1 isolated runtime."""

from __future__ import annotations

import asyncio
import csv
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
PERF = ROOT / "performance"
LOCAL = PERF / ".local"
RESULTS = PERF / "results" / "stage_11_2"
BACKEND_PYTHON = BACKEND / "venv" / "Scripts" / "python.exe"
PERF_PYTHON = PERF / ".venv" / "Scripts" / "python.exe"
API_HOST, API_PORT = "127.0.0.1", 18111
REDIS_URL = "redis://127.0.0.1:6381/0"
DATABASE = "sqms_test_perf_20261202"
sys.path.insert(0, str(PERF))
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(PERF / ".venv" / "Lib" / "site-packages"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text
from sqlalchemy.engine import make_url
from redis import Redis
from run_baselines import read_environment, stop_process, wait_ready
from http_client import request
from monitor import ResourceMonitor
from suite import Suite


def port_available(host: str, port: int) -> bool:
    with socket.socket() as sock:
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


async def database_identity(url: str) -> dict:
    engine = create_async_engine(url, connect_args={"timeout": 3})
    try:
        async with engine.connect() as db:
            identity = {
                "database": (await db.execute(text("SELECT current_database()"))).scalar(),
                "alembic_revision": (await db.execute(text("SELECT version_num FROM alembic_version"))).scalar(),
                "active_sessions": int((await db.execute(text("SELECT COUNT(*) FROM service_sessions WHERE status='ACTIVE'"))).scalar()),
                "historical_orders": int((await db.execute(text("SELECT COUNT(*) FROM orders"))).scalar()),
                "max_connections": int((await db.execute(text("SHOW max_connections"))).scalar()),
                "postgres_version": (await db.execute(text("SHOW server_version"))).scalar(),
            }
        return identity
    finally:
        await engine.dispose()


async def run_integrity(env: dict[str, str], run_id: str, name: str) -> dict:
    env = env.copy()
    relative = Path("stage_11_2") / run_id / f"{name}-integrity.json"
    env["SQMS_PERF_INTEGRITY_FILENAME"] = relative.as_posix()
    proc = await asyncio.create_subprocess_exec(
        str(BACKEND_PYTHON), str(PERF / "validation" / "verify_integrity.py"),
        cwd=str(ROOT), env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=120)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return {"valid": False, "error": "integrity_check_timeout"}
    if proc.returncode != 0:
        return {"valid": False, "exit_code": proc.returncode,
                "error_output": stderr.decode("utf-8", "replace")[-2000:]}
    return json.loads((PERF / "results" / relative).read_text(encoding="utf-8"))


async def integrity_gate(suite: Suite, env: dict[str, str], run_id: str, name: str, run_dir: Path) -> dict:
    stage = await suite.database_integrity()
    global_result = await run_integrity(env, run_id, name)
    combined = {"scenario": name, "stage_session_checks": stage,
                "global_database_checks": global_result,
                "valid": stage.get("valid", False) and global_result.get("valid", False)}
    (run_dir / f"{name}-stage-invariants.json").write_text(json.dumps(combined, indent=2, default=str) + "\n", encoding="utf-8")
    return combined


async def preauthenticate(suite: Suite, fixture: dict, token_path: Path) -> dict:
    started = time.perf_counter()
    result = await suite.authenticate_all()
    token_path.write_text(json.dumps({str(key): value for key, value in suite.tokens.items()}, indent=2), encoding="utf-8")
    result["token_file"] = str(token_path.relative_to(ROOT))
    result["role_token_count"] = len(suite.role_tokens)
    return result | {"completed_in_s": round(time.perf_counter() - started, 3)}


def safe_to_escalate(monitor: ResourceMonitor, results: list[dict]) -> bool:
    if monitor.unsafe_reasons:
        return False
    for result in results:
        attempted = max(1, int(result.get("attempted", 0)))
        unexpected = int(result.get("unexpected", 0))
        if unexpected / attempted >= .01 or result.get("rate_limit_429", 0):
            return False
    return True


async def run_sustained(level: int, run_id: str, env: dict[str, str], monitor: ResourceMonitor,
                        steady_seconds: int = 120, *, spawn_rate: int = 10,
                        user_offset: int = 0) -> dict:
    ramp = (level + spawn_rate - 1) // spawn_rate + 3
    name = f"{run_id}-sustained-{level}users"
    local_env = env.copy()
    local_env.update({"SQMS_PERF_RUN_NAME": name, "SQMS_PERF_RAMPUP_SECONDS": str(ramp),
                      "SQMS_PERF_TARGET_USERS": str(level),
                      "SQMS_PERF_USER_OFFSET": str(user_offset),
                      "SQMS_PERF_RESULTS_DIR": str(RESULTS / run_id),
                      "SQMS_PERF_LIFECYCLE_FILE": str(RESULTS / run_id / f"{name}-lifecycle.jsonl"),
                      "SQMS_PERF_FIXTURE_FILE": str(LOCAL / "stage11_2_fixtures.json"),
                      "SQMS_PERF_TARGET_SESSION_MODE": "multi"})
    command = [str(PERF_PYTHON), "-m", "locust", "-f", str(PERF / "stage_11_2" / "locustfile.py"),
               "--headless", "--host", f"http://{API_HOST}:{API_PORT}", "--users", str(level),
               "--spawn-rate", str(spawn_rate), "--run-time", f"{steady_seconds + ramp}s",
               "--stop-timeout", "20",
               "--csv", str(RESULTS / run_id / name), "--csv-full-history", "--exit-code-on-error", "1"]
    log_path = RESULTS / run_id / f"{name}-locust.log"
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(command, cwd=ROOT, env=local_env, stdout=log, stderr=subprocess.STDOUT,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        monitor.set_phase(name, loadgen_pid=process.pid)
        timeout = steady_seconds + ramp + 180
        start = time.perf_counter()
        while process.poll() is None and time.perf_counter() - start < timeout:
            if monitor.unsafe_reasons:
                stop_process(process)
                lifecycle_path = RESULTS / run_id / f"{name}-lifecycle.jsonl"
                started_ids, response_ids, statuses, latencies = set(), set(), {}, []
                if lifecycle_path.is_file():
                    with lifecycle_path.open(encoding="utf-8") as lifecycle_file:
                        for line in lifecycle_file:
                            try:
                                event = json.loads(line)
                            except json.JSONDecodeError:
                                continue
                            if event.get("event") == "request_started":
                                started_ids.add(event.get("request_id"))
                            elif event.get("event") == "response_received":
                                response_ids.add(event.get("request_id"))
                                code = str(event.get("status"))
                                statuses[code] = statuses.get(code, 0) + 1
                                if event.get("elapsed_ms") is not None:
                                    latencies.append(float(event["elapsed_ms"]))
                check_engine = create_async_engine(env["DATABASE_URL"], connect_args={"timeout": 3}, pool_size=1, max_overflow=0)
                try:
                    async with check_engine.connect() as db:
                        committed = (await db.execute(text("SELECT COUNT(*) FROM orders WHERE idempotency_key LIKE :prefix"),
                            {"prefix": f"s112-sustained-{name}-%"})).scalar_one()
                        unique_keys = (await db.execute(text("SELECT COUNT(DISTINCT idempotency_key) FROM orders WHERE idempotency_key LIKE :prefix"),
                            {"prefix": f"s112-sustained-{name}-%"})).scalar_one()
                finally:
                    await check_engine.dispose()
                partial = {"name": name, "stopped_for_resource_guard": monitor.unsafe_reasons,
                    "valid": False, "locust_exit_code": process.returncode,
                    "lifecycle_reconciliation": {"started": len(started_ids), "responses": len(response_ids),
                        "pending_or_cancelled": len(started_ids - response_ids), "status_counts": statuses,
                        "transport_errors": max(0, len(started_ids) - len(response_ids)),
                        "committed_201_responses": statuses.get("201", 0),
                        "postgres_committed_unique_orders": int(committed),
                        "postgres_distinct_idempotency_keys": int(unique_keys),
                        "committed_without_captured_201_response": max(0, int(committed)-statuses.get("201", 0)),
                        "completed_response_latency_ms": {"p50": sorted(latencies)[int((len(latencies)-1)*.50)] if latencies else None,
                            "p95": sorted(latencies)[int((len(latencies)-1)*.95)] if latencies else None,
                            "p99": sorted(latencies)[int((len(latencies)-1)*.99)] if latencies else None}}}
                (RESULTS / run_id / f"{name}-partial-reconciliation.json").write_text(
                    json.dumps(partial, indent=2) + "\n", encoding="utf-8")
                return partial
            await asyncio.sleep(1)
        if process.poll() is None:
            stop_process(process)
            return {"name": name, "error": "locust_timeout", "valid": False}
        exit_code = process.returncode
    summary_path = RESULTS / run_id / f"{name}-order-summary.json"
    csv_stats = RESULTS / run_id / f"{name}_stats.csv"
    if not summary_path.is_file():
        tail = log_path.read_text(encoding="utf-8", errors="replace")[-2000:]
        return {"name": name, "locust_exit_code": exit_code, "error": "missing_locust_summary",
                "log_tail": tail, "valid": False}
    result = json.loads(summary_path.read_text(encoding="utf-8"))
    result["locust_exit_code"] = exit_code
    result["stats_csv"] = csv_stats.name if csv_stats.is_file() else None
    lifecycle_path = RESULTS / run_id / f"{name}-lifecycle.jsonl"
    started_requests, responses, transport_errors = {}, {}, 0
    status_counts, latencies = {}, []
    if lifecycle_path.is_file():
        with lifecycle_path.open(encoding="utf-8") as events_file:
            for line in events_file:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event.get("event") == "request_started":
                    started_requests[event["request_id"]] = event
                elif event.get("event") == "response_received":
                    responses[event["request_id"]] = event
                    code = str(event.get("status"))
                    status_counts[code] = status_counts.get(code, 0) + 1
                    if event.get("elapsed_ms") is not None:
                        latencies.append(float(event["elapsed_ms"]))
                elif event.get("event") == "transport_error":
                    transport_errors += 1
    prefix = f"s112-sustained-{name}-"
    async_engine = create_async_engine(env["DATABASE_URL"], connect_args={"timeout": 3}, pool_size=1, max_overflow=0)
    try:
        async with async_engine.connect() as db:
            committed = (await db.execute(text("SELECT COUNT(*) FROM orders WHERE idempotency_key LIKE :prefix"),
                {"prefix": prefix + "%"})).scalar_one()
            unique_keys = (await db.execute(text("SELECT COUNT(DISTINCT idempotency_key) FROM orders WHERE idempotency_key LIKE :prefix"),
                {"prefix": prefix + "%"})).scalar_one()
    finally:
        await async_engine.dispose()
    pending = sorted(set(started_requests) - set(responses))
    result["lifecycle_reconciliation"] = {"started": len(started_requests), "responses": len(responses),
        "pending_or_cancelled": len(pending), "transport_errors": transport_errors,
        "status_counts": status_counts, "committed_201_responses": status_counts.get("201", 0),
        "postgres_committed_unique_orders": int(committed), "postgres_distinct_idempotency_keys": int(unique_keys),
        "committed_without_captured_201_response": max(0, int(committed) - status_counts.get("201", 0)),
        "response_latency_ms": {"p50": sorted(latencies)[int((len(latencies)-1)*.50)] if latencies else None,
            "p95": sorted(latencies)[int((len(latencies)-1)*.95)] if latencies else None,
            "p99": sorted(latencies)[int((len(latencies)-1)*.99)] if latencies else None}}
    reconciliation = result["lifecycle_reconciliation"]
    reconciliation["request_throughput_per_second"] = round(len(responses) / max(.001, result.get("actual_duration_seconds", 0)), 4)
    reconciliation["status_counts_match_locust_events"] = status_counts == result.get("http_status_distribution", {})
    reconciliation["response_count_matches_locust_stats"] = len(responses) == result.get("locust_total_requests")
    reconciliation["unique_commit_count_matches_created_responses"] = int(committed) == status_counts.get("201", 0)
    (RESULTS / run_id / f"{name}-lifecycle-reconciliation.json").write_text(
        json.dumps(result["lifecycle_reconciliation"], indent=2) + "\n", encoding="utf-8")
    result["lifecycle_file"] = lifecycle_path.name if lifecycle_path.is_file() else None
    result["valid"] = (exit_code == 0 and result["unexpected_http_responses"] == 0
        and result["http_429_rate_limit_responses"] == 0 and not pending
        and reconciliation["transport_errors"] == 0
        and reconciliation["status_counts_match_locust_events"]
        and reconciliation["response_count_matches_locust_stats"]
        and reconciliation["unique_commit_count_matches_created_responses"])
    summary_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


async def main() -> int:
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir = RESULTS / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    fixture_path = LOCAL / "stage11_2_fixtures.json"
    token_path = LOCAL / f"{run_id}-stage11_2-tokens.json"
    if not BACKEND_PYTHON.is_file() or not PERF_PYTHON.is_file() or not fixture_path.is_file():
        raise SystemExit("Required prepared Python environments or Stage 11.2 fixture manifest are missing.")
    redis_client = Redis.from_url(REDIS_URL, socket_connect_timeout=1, socket_timeout=1)
    if not redis_client.ping():
        raise SystemExit("Isolated WSL Redis PING failed; stopping before workload execution.")
    redis_info = redis_client.info("server")
    redis_db0_keys = redis_client.dbsize()
    env = read_environment(DATABASE)
    env.update({"SQMS_PERF_REDIS_URL": REDIS_URL, "REDIS_URL": REDIS_URL, "RATE_LIMIT_ENABLED": "True",
                "SQMS_PERF_DATABASE": DATABASE, "SQMS_PERF_BASE_URL": f"http://{API_HOST}:{API_PORT}",
                "SQMS_PERF_RESULTS_DIR": str(run_dir), "SQMS_PERF_FIXTURE_FILE": str(fixture_path)})
    os.environ.update({key: env[key] for key in ("DATABASE_URL", "REDIS_URL", "RATE_LIMIT_ENABLED", "DEBUG", "ENVIRONMENT")})
    from app.core.config import settings
    if (settings.REDIS_URL != REDIS_URL or not settings.RATE_LIMIT_ENABLED
            or make_url(settings.DATABASE_URL).database != DATABASE):
        raise SystemExit("Runtime settings do not match the isolated Redis/rate-limit configuration.")
    identity = await database_identity(env["DATABASE_URL"])
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    if identity["database"] != DATABASE or fixture.get("database") != DATABASE:
        raise SystemExit("Preflight target mismatch; refusing to run any workload.")
    if not port_available(API_HOST, API_PORT):
        raise SystemExit(f"Test API port {API_PORT} is already in use; refusing to attach.")

    import psutil
    import platform
    from monitor import ResourceMonitor
    monitor_engine = create_async_engine(env["DATABASE_URL"], connect_args={"timeout": 3}, pool_size=2, max_overflow=0)
    monitor = ResourceMonitor(monitor_engine, REDIS_URL, run_dir)
    monitor_metadata = await monitor.initialize()
    monitor.set_phase("preflight")
    await monitor.start()
    await monitor.sample()
    app_log = LOCAL / f"{run_id}-stage11_2-api.log"
    api_log = app_log.open("ab")
    api_process = None
    suite_engine = None
    manifest = {"run_id": run_id, "started_at_utc": datetime.now(timezone.utc).isoformat(),
                "database": identity, "redis_endpoint": REDIS_URL, "redis_ping": "PONG",
                "redis_version": redis_info.get("redis_version"), "redis_db0_keys_at_start": redis_db0_keys,
                "rate_limit_enabled": bool(settings.RATE_LIMIT_ENABLED), "worker_count": 1,
                "hardware": {"platform": platform.platform(), "logical_cpu_count": psutil.cpu_count(logical=True),
                             "physical_cpu_count": psutil.cpu_count(logical=False),
                             "ram_total_bytes": psutil.virtual_memory().total,
                             "ram_available_at_preflight_bytes": psutil.virtual_memory().available},
                "auto_reload": False, "monitoring": monitor_metadata,
                "configuration": {"rate_limit_window_s": settings.RATE_LIMIT_WINDOW_SECONDS,
                                  "login_per_minute": settings.RATE_LIMIT_LOGIN_PER_MINUTE,
                                  "order_per_minute": settings.RATE_LIMIT_ORDER_PER_MINUTE,
                                  "read_per_minute": settings.RATE_LIMIT_READ_PER_MINUTE,
                                  "admin_mutation_per_minute": settings.RATE_LIMIT_ADMIN_MUTATION_PER_MINUTE,
                                  "database_pool_size": 5,
                                  "database_max_overflow": 10, "postgres_max_connections": identity["max_connections"]},
                "fixture_manifest": "performance/.local/stage11_2_fixtures.json",
                "scenarios": [], "stop_reason": None}
    (run_dir / "run-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    try:
        if monitor.unsafe_reasons:
            manifest["status"] = "stopped_before_api_start"
            manifest["stop_reason"] = "; ".join(monitor.unsafe_reasons)
            return 2
        api_command = [str(BACKEND_PYTHON), "-m", "uvicorn", "app.main:app", "--host", API_HOST,
                       "--port", str(API_PORT), "--workers", "1"]
        api_process = subprocess.Popen(api_command, cwd=BACKEND, env=env, stdout=api_log, stderr=subprocess.STDOUT,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        env["SQMS_PERF_API_PID"] = str(api_process.pid)
        monitor.api_pid = api_process.pid
        monitor.set_phase("readiness")
        wait_ready(f"http://{API_HOST}:{API_PORT}", api_process, env)
        suite_engine = create_async_engine(env["DATABASE_URL"], pool_pre_ping=True)
        suite = Suite(API_HOST, API_PORT, f"http://{API_HOST}:{API_PORT}", fixture, suite_engine, run_dir)
        initial_snapshot = await suite.save_baseline_db_snapshot()
        manifest["historical_snapshot"] = initial_snapshot
        manifest["readiness"] = {"health_ready": True, "api_pid": api_process.pid}

        monitor.set_phase("authentication-preparation")
        auth = await preauthenticate(suite, fixture, token_path)
        manifest["authentication_preparation"] = auth
        env["SQMS_PERF_TOKEN_FILE"] = str(token_path)
        manifest["customer_accounts"] = len(fixture["users"]["customer"])
        manifest["source_ip_behavior"] = "Distinct simulated clients bind to 127.0.0.2-127.0.0.254; login preparation was outside burst timings."
        (run_dir / "run-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

        # Establish a baseline for the measured short shared-IP login protection scenario.
        monitor.set_phase("shared-ip-rate-limit")
        rate_result = await suite.shared_ip_rate_limit()
        manifest["scenarios"].append({"name": "shared-ip-rate-limit", "valid": rate_result["valid"]})
        integrity = await integrity_gate(suite, env, run_id, "shared-ip-rate-limit", run_dir)
        if not rate_result["valid"] or not integrity["valid"]:
            manifest["stop_reason"] = "shared-IP rate-limit or integrity check failed"
            raise RuntimeError(manifest["stop_reason"])

        burst_results = []
        sizes = (100, 250, 500)
        for mode in ("single", "multi"):
            targets = [fixture["stage_11_2"]["counters"]["single-counter"]] if mode == "single" else [
                fixture["stage_11_2"]["counters"][f"multi-counter-{i}"] for i in range(1, 5)]
            for size in sizes:
                if monitor.unsafe_reasons:
                    manifest["stop_reason"] = "; ".join(monitor.unsafe_reasons)
                    break
                name = f"{mode}-counter-burst-{size}"
                monitor.set_phase(name)
                result = await suite.burst_orders(name, list(range(size)), targets)
                result["order_throughput_per_second"] = round(result["successfully_created"] / max(result["dispatch"]["dispatch_window_s"], .001), 4)
                stage_integrity = await integrity_gate(suite, env, run_id, name, run_dir)
                result["integrity_valid_after_workload"] = stage_integrity["valid"]
                result["unexpected_error_rate"] = round(result["unexpected"] / max(1, result["attempted"]), 6)
                result["valid"] = result["unexpected_error_rate"] < .01 and stage_integrity["valid"] and result["rate_limit_429"] == 0
                suite.save(name, result)
                burst_results.append(result)
                manifest["scenarios"].append({"name": name, "valid": result["unexpected"] == 0 and result["successfully_created"] == size and stage_integrity["valid"]})
                if not stage_integrity["valid"]:
                    manifest["stop_reason"] = f"integrity failure after {name}"
                    break
                if not safe_to_escalate(monitor, [result]):
                    manifest["stop_reason"] = f"unexpected failures, rate limiting or resource guard after {name}"
                    break
            if manifest["stop_reason"]:
                break

        if not manifest["stop_reason"]:
            comparisons = []
            for size in (100, 250, 500):
                single = next(row for row in burst_results if row["name"] == f"single-counter-burst-{size}")
                multi = next(row for row in burst_results if row["name"] == f"multi-counter-burst-{size}")
                comparisons.append({"attempts": size,
                                    "single_committed_orders_per_second": single["order_throughput_per_second"],
                                    "multi_committed_orders_per_second": multi["order_throughput_per_second"],
                                    "single_p95_ms": single["p95_ms"], "multi_p95_ms": multi["p95_ms"],
                                    "single_p99_ms": single["p99_ms"], "multi_p99_ms": multi["p99_ms"],
                                    "single_completion_s": single["dispatch"]["dispatch_window_s"],
                                    "multi_completion_s": multi["dispatch"]["dispatch_window_s"],
                                    "single_peak_in_flight": single["dispatch"]["peak_in_flight"],
                                    "multi_peak_in_flight": multi["dispatch"]["peak_in_flight"]})
            manifest["single_multi_comparison"] = comparisons
            (run_dir / "single-multi-comparison.json").write_text(json.dumps(comparisons, indent=2) + "\n", encoding="utf-8")

        if not manifest["stop_reason"]:
            monitor.set_phase("concurrent-idempotency")
            idem = await suite.idempotency_suite()
            idem_price = await suite.replay_after_mutations_and_close()
            integrity = await integrity_gate(suite, env, run_id, "idempotency-final", run_dir)
            manifest["scenarios"].append({"name": "idempotency", "valid": idem["valid"] and idem_price["valid"] and integrity["valid"]})
            if not idem["valid"] or not idem_price["valid"] or not integrity["valid"]:
                manifest["stop_reason"] = "idempotency or integrity check failed"

        if not manifest["stop_reason"]:
            monitor.set_phase("session-closure-races")
            closure = await suite.closure_races()
            integrity = await integrity_gate(suite, env, run_id, "closure-race-final", run_dir)
            manifest["scenarios"].append({"name": "session-closure-races", "valid": closure["valid"] and integrity["valid"]})
            if not closure["valid"] or not integrity["valid"]:
                manifest["stop_reason"] = "session closure race correctness or integrity failure"

        if not manifest["stop_reason"]:
            monitor.set_phase("concurrent-staff-operations")
            staff = await suite.staff_suite()
            integrity = await integrity_gate(suite, env, run_id, "staff-final", run_dir)
            manifest["scenarios"].append({"name": "concurrent-staff-operations", "valid": staff["valid"] and integrity["valid"]})
            if not staff["valid"] or not integrity["valid"]:
                manifest["stop_reason"] = "staff concurrency or integrity check failed"

        if not manifest["stop_reason"]:
            monitor.set_phase("transaction-rollback")
            rollback = await suite.rollback_suite()
            integrity = await integrity_gate(suite, env, run_id, "rollback-final", run_dir)
            manifest["scenarios"].append({"name": "transaction-rollback", "valid": rollback["valid"] and integrity["valid"]})
            if not rollback["valid"] or not integrity["valid"]:
                manifest["stop_reason"] = "rollback or integrity check failed"

        sustained_results = []
        if not manifest["stop_reason"]:
            for level in (100, 250, 500):
                if monitor.unsafe_reasons:
                    manifest["stop_reason"] = "; ".join(monitor.unsafe_reasons)
                    break
                monitor.set_phase(f"sustained-{level}-customers")
                sustained_counters = [fixture["stage_11_2"]["counters"][f"multi-counter-{i}"] for i in range(1, 5)]
                queue_before = await suite.queue_state(sustained_counters)
                sustained = await run_sustained(level, run_id, env, monitor, steady_seconds=120)
                sustained_results.append(sustained)
                queue_after = await suite.queue_state(sustained_counters)
                sustained["queue_before"] = queue_before
                sustained["queue_after"] = queue_after
                sustained["queue_accumulation"] = {
                    key: {"new_committed_orders": queue_after[key]["committed_orders"] - queue_before[key]["committed_orders"],
                          "waiting_change": queue_after[key]["waiting_or_in_service"] - queue_before[key]["waiting_or_in_service"]}
                    for key in queue_before
                }
                (run_dir / f"{sustained.get('run_name', f'sustained-{level}')}-order-summary.json").write_text(
                    json.dumps(sustained, indent=2, default=str) + "\n", encoding="utf-8")
                stage_integrity = await integrity_gate(suite, env, run_id, f"sustained-{level}", run_dir)
                manifest["scenarios"].append({"name": f"sustained-{level}-customers", "valid": sustained.get("valid", False) and stage_integrity["valid"]})
                if not sustained.get("valid") or not stage_integrity["valid"]:
                    manifest["stop_reason"] = f"unexpected errors, rate limiting or integrity failure after sustained-{level}"
                    break

        # Recheck authoritative invariants and preserve the Stage 11.1 history fingerprint.
        final_integrity = await integrity_gate(suite, env, run_id, "final", run_dir)
        final_snapshot = await suite.save_baseline_db_snapshot(initial_snapshot["baseline_max_order_id"])
        historic_preserved = (final_snapshot["existing_order_fingerprint"] == initial_snapshot["existing_order_fingerprint"]
                              and final_snapshot["existing_item_fingerprint"] == initial_snapshot["existing_item_fingerprint"]
                              and final_snapshot["existing_order_count"] == initial_snapshot["existing_order_count"]
                              and final_snapshot["existing_item_count"] == initial_snapshot["existing_item_count"])
        manifest["final_integrity"] = final_integrity
        session_integrity = await suite.verify_stage_sessions()
        manifest["stage_session_integrity"] = session_integrity
        manifest["historical_records_preserved"] = historic_preserved
        manifest["bursts"] = burst_results
        manifest["sustained"] = sustained_results
        manifest["suite_scenarios"] = suite.completed
        if not final_integrity["valid"] or not session_integrity["valid"] or not historic_preserved:
            manifest["stop_reason"] = manifest["stop_reason"] or "final integrity or historical record preservation failed"
        if not all(item.get("valid", False) for item in manifest["scenarios"]):
            manifest["stop_reason"] = manifest["stop_reason"] or "one or more stage acceptance scenarios did not pass"
        manifest["status"] = "completed" if not manifest["stop_reason"] else "stopped"
        manifest["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        return 0 if not manifest["stop_reason"] else 2
    except Exception as exc:
        manifest["status"] = "failed"
        manifest["error_type"] = type(exc).__name__
        manifest["error"] = str(exc)[:1000]
        manifest["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        raise
    finally:
        if api_process is not None:
            stop_process(api_process)
        if suite_engine is not None:
            await suite_engine.dispose()
        api_log.close()
        monitor_state = await monitor.stop()
        manifest["monitor_result"] = monitor_state
        manifest["resource_guard_reasons"] = monitor.unsafe_reasons
        manifest["finished_at_utc"] = manifest.get("finished_at_utc") or datetime.now(timezone.utc).isoformat()
        (run_dir / "run-manifest.json").write_text(json.dumps(manifest, indent=2, default=str) + "\n", encoding="utf-8")
        await monitor_engine.dispose()
        token_path.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        exit_code = asyncio.run(main())
    except KeyboardInterrupt:
        exit_code = 130
    raise SystemExit(exit_code)
