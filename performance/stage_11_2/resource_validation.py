"""Small live run to verify process-tree CPU/RSS sampling after the fix."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PERF = ROOT / "performance"
BACKEND = ROOT / "backend"
sys.path[:0] = [str(PERF), str(BACKEND), str(PERF / ".venv" / "Lib" / "site-packages"), str(PERF / "stage_11_2")]

from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.engine import make_url
from redis import Redis
from run_baselines import read_environment, stop_process, wait_ready
from runner import run_sustained, run_integrity, port_available
from monitor import ResourceMonitor
import runner as stage_runner
from gap_closure import authenticate_customers, HOST, PORT, DB, REDIS


async def main() -> int:
    stage_runner.API_PORT = PORT
    run_id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-resource-validation")
    results_root = PERF / "results" / "stage_11_2"
    run_dir = results_root / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    fixture_path = PERF / ".local" / "stage11_2_fixtures.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    env = read_environment(DB)
    env.update({"SQMS_PERF_REDIS_URL": REDIS, "REDIS_URL": REDIS, "RATE_LIMIT_ENABLED": "True",
                "SQMS_PERF_DATABASE": DB, "SQMS_PERF_BASE_URL": f"http://{HOST}:{PORT}",
                "SQMS_PERF_RESULTS_DIR": str(results_root), "SQMS_PERF_FIXTURE_FILE": str(fixture_path)})
    if make_url(env["DATABASE_URL"]).database != DB or fixture.get("database") != DB:
        raise RuntimeError("isolated performance database mismatch")
    if not Redis.from_url(REDIS, socket_connect_timeout=1).ping():
        raise RuntimeError("isolated Redis PING failed")
    if not port_available(HOST, PORT):
        raise RuntimeError(f"isolated API port {PORT} is occupied")
    import psutil
    before = psutil.virtual_memory()
    engine = create_async_engine(env["DATABASE_URL"], connect_args={"timeout": 10}, pool_size=2, max_overflow=0)
    monitor = ResourceMonitor(engine, REDIS, run_dir)
    monitor_info = await monitor.initialize()
    await monitor.start()
    log_path = PERF / ".local" / f"{run_id}-api.log"
    log = log_path.open("ab")
    api = None
    try:
        api = subprocess.Popen([str(BACKEND / "venv" / "Scripts" / "python.exe"), "-m", "uvicorn",
            "app.main:app", "--host", HOST, "--port", str(PORT), "--workers", "1"],
            cwd=BACKEND, env=env, stdout=log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        monitor.set_api_pid(api.pid)
        wait_ready(f"http://{HOST}:{PORT}", api, env)
        token_file = PERF / ".local" / f"{run_id}-tokens.json"
        await authenticate_customers(fixture, 10, 600, token_file)
        env["SQMS_PERF_TOKEN_FILE"] = str(token_file)
        monitor.set_phase("resource-validation-10users")
        result = await run_sustained(10, run_id, env, monitor, steady_seconds=8, spawn_rate=5, user_offset=600)
        token_file.unlink(missing_ok=True)
        final_integrity = await run_integrity(env, run_id, "resource-validation-final")
        monitor_result = await monitor.stop()
        final = {"database": DB, "redis": REDIS, "rate_limit_enabled": True,
                 "host_preflight_available_bytes": before.available, "monitor_initialization": monitor_info,
                 "load_result": result, "monitor_result": monitor_result,
                 "global_integrity": final_integrity}
        (run_dir / "resource-validation.json").write_text(json.dumps(final, indent=2, default=str) + "\n", encoding="utf-8")
        print(json.dumps({"run_id": run_id, "load": {k: result.get(k) for k in ("peak_concurrent_users", "actual_ramp_up_seconds", "actual_steady_state_seconds", "lifecycle_reconciliation", "valid")},
            "monitor": monitor_result, "integrity_valid": final_integrity.get("valid")}, indent=2))
        return 0 if result.get("valid") and final_integrity.get("valid") else 1
    finally:
        if not monitor.stop_event.is_set():
            await monitor.stop()
        if api is not None:
            stop_process(api)
        log.close()
        await engine.dispose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
