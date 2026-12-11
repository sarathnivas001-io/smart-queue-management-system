"""Continue Stage 11.2 after the measured burst/idempotency scenarios."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PERF = ROOT / "performance"
LOCAL = PERF / ".local"
RESULTS = PERF / "results" / "stage_11_2"
sys.path.insert(0, str(PERF))
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(PERF / ".venv" / "Lib" / "site-packages"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import runner
from monitor import ResourceMonitor
from suite import Suite
from sqlalchemy.ext.asyncio import create_async_engine
from redis import Redis
from sqlalchemy import text


async def main() -> int:
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-resume"
    run_dir = RESULTS / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    fixture_path = LOCAL / "stage11_2_fixtures.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    token_path = LOCAL / f"{run_id}-tokens.json"
    env = runner.read_environment(runner.DATABASE)
    env.update({"SQMS_PERF_REDIS_URL": runner.REDIS_URL, "REDIS_URL": runner.REDIS_URL,
                "RATE_LIMIT_ENABLED": "True", "SQMS_PERF_DATABASE": runner.DATABASE,
                "SQMS_PERF_BASE_URL": f"http://{runner.API_HOST}:{runner.API_PORT}",
                "SQMS_PERF_RESULTS_DIR": str(run_dir), "SQMS_PERF_FIXTURE_FILE": str(fixture_path)})
    os.environ.update({key: env[key] for key in ("DATABASE_URL", "REDIS_URL", "RATE_LIMIT_ENABLED", "DEBUG", "ENVIRONMENT")})
    from app.core.config import settings
    if (settings.REDIS_URL != runner.REDIS_URL or not settings.RATE_LIMIT_ENABLED
            or settings.DATABASE_URL != env["DATABASE_URL"]):
        raise SystemExit("Resume runtime settings differ from the isolated performance environment.")
    redis = Redis.from_url(runner.REDIS_URL, socket_connect_timeout=1, socket_timeout=1)
    if not redis.ping():
        raise SystemExit("Isolated Redis PING failed; resume stopped before workload.")
    identity = await runner.database_identity(env["DATABASE_URL"])
    if identity["database"] != runner.DATABASE or fixture.get("database") != runner.DATABASE:
        raise SystemExit("Resume database identity mismatch.")
    with socket.socket() as sock:
        try:
            sock.bind((runner.API_HOST, runner.API_PORT))
        except OSError as exc:
            raise SystemExit(f"API port is occupied; resume will not attach: {exc}")

    monitor_engine = create_async_engine(env["DATABASE_URL"], connect_args={"timeout": 3}, pool_size=2, max_overflow=0)
    monitor = ResourceMonitor(monitor_engine, runner.REDIS_URL, run_dir)
    monitor_meta = await monitor.initialize()
    await monitor.start()
    api_log_path = LOCAL / f"{run_id}-api.log"
    api_log = api_log_path.open("ab")
    api_process = None
    suite_engine = None
    manifest = {"run_id": run_id, "started_at_utc": datetime.now(timezone.utc).isoformat(),
                "continuation_of": "20261202-211317", "database": identity,
                "redis_endpoint": runner.REDIS_URL, "redis_ping": "PONG",
                "rate_limit_enabled": bool(settings.RATE_LIMIT_ENABLED), "monitoring": monitor_meta,
                "scenarios": [], "status": "running", "notes": [
                    "Reused existing Stage 11.2 fixtures and preserved burst/idempotency exports.",
                    "Closed-session order rejection is evaluated against current router behavior; API_CONTRACT.md specifies 409 while implementation returns 404."]}
    try:
        monitor.set_phase("resume-readiness")
        command = [str(runner.BACKEND_PYTHON), "-m", "uvicorn", "app.main:app", "--host",
                   runner.API_HOST, "--port", str(runner.API_PORT), "--workers", "1"]
        api_process = subprocess.Popen(command, cwd=runner.BACKEND, env=env, stdout=api_log,
                                       stderr=subprocess.STDOUT,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        env["SQMS_PERF_API_PID"] = str(api_process.pid)
        monitor.api_pid = api_process.pid
        runner.wait_ready(f"http://{runner.API_HOST}:{runner.API_PORT}", api_process, env)
        suite_engine = create_async_engine(env["DATABASE_URL"], pool_pre_ping=True)
        suite = Suite(runner.API_HOST, runner.API_PORT, f"http://{runner.API_HOST}:{runner.API_PORT}",
                      fixture, suite_engine, run_dir)
        initial_integrity = await runner.integrity_gate(suite, env, run_id, "resume-start", run_dir)
        if not initial_integrity["valid"]:
            raise RuntimeError("Resume initial database integrity gate failed.")
        monitor.set_phase("resume-authentication")
        auth = await runner.preauthenticate(suite, fixture, token_path)
        env["SQMS_PERF_TOKEN_FILE"] = str(token_path)
        manifest["authentication_preparation"] = auth

        if monitor.unsafe_reasons:
            raise RuntimeError("Resource guard tripped before resume tests: " + "; ".join(monitor.unsafe_reasons))
        monitor.set_phase("staff-queue-advance")
        staff_queue = await suite.queue_activity_suite()
        staff_integrity = await runner.integrity_gate(suite, env, run_id, "resume-staff-queue", run_dir)
        manifest["staff_queue_advance"] = staff_queue
        manifest["scenarios"].append({"name": "staff-queue-advance", "valid": staff_queue["valid"] and staff_integrity["valid"]})
        if not staff_queue["valid"] or not staff_integrity["valid"]:
            raise RuntimeError("Staff queue-advance or integrity gate failed; stopping escalation.")
        manifest["same_token_and_status_races"] = "completed in 20261202-211840-resume; see exported JSON metrics"

        monitor.set_phase("transaction-rollback")
        rollback = await suite.rollback_suite()
        rollback_integrity = await runner.integrity_gate(suite, env, run_id, "resume-rollback", run_dir)
        manifest["rollback"] = rollback
        manifest["scenarios"].append({"name": "transaction-rollback", "valid": rollback["valid"] and rollback_integrity["valid"]})
        if not rollback["valid"] or not rollback_integrity["valid"]:
            raise RuntimeError("Transaction rollback or integrity gate failed; stopping escalation.")

        sustained = []
        for level in (100, 250, 500):
            if monitor.unsafe_reasons:
                raise RuntimeError("Resource guard tripped before sustained tier: " + "; ".join(monitor.unsafe_reasons))
            monitor.set_phase(f"sustained-{level}")
            result = await runner.run_sustained(level, run_id, env, monitor, steady_seconds=120)
            sustained.append(result)
            integrity = await runner.integrity_gate(suite, env, run_id, f"resume-sustained-{level}", run_dir)
            manifest["scenarios"].append({"name": f"sustained-{level}-users", "valid": result.get("valid", False) and integrity["valid"]})
            if not result.get("valid") or not integrity["valid"]:
                manifest["stop_reason"] = f"sustained-{level} response or integrity failure"
                break
        manifest["sustained"] = sustained
        manifest["stage_session_integrity"] = await suite.verify_stage_sessions()
        manifest["final_integrity"] = await runner.integrity_gate(suite, env, run_id, "resume-final", run_dir)
        manifest["status"] = "completed" if all(x.get("valid") for x in manifest["scenarios"]) and manifest["stage_session_integrity"]["valid"] else "stopped"
        manifest["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        return 0 if manifest["status"] == "completed" else 2
    except Exception as exc:
        manifest["status"] = "stopped"
        manifest["error_type"] = type(exc).__name__
        manifest["stop_reason"] = str(exc)[:1000]
        return 2
    finally:
        if api_process is not None:
            runner.stop_process(api_process)
        if suite_engine is not None:
            await suite_engine.dispose()
        api_log.close()
        manifest["monitor_result"] = await monitor.stop()
        manifest["resource_guard_reasons"] = monitor.unsafe_reasons
        manifest["finished_at_utc"] = manifest.get("finished_at_utc") or datetime.now(timezone.utc).isoformat()
        (run_dir / "resume-manifest.json").write_text(json.dumps(manifest, indent=2, default=str) + "\n", encoding="utf-8")
        await monitor_engine.dispose()
        token_path.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
