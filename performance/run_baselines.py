"""Prepare an isolated SQMS performance DB and run smoke plus controlled baselines."""

from __future__ import annotations

import argparse
import json
import math
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values
from redis import Redis
from sqlalchemy.engine import make_url


ROOT = Path(__file__).resolve().parent.parent
PERF = ROOT / "performance"
BACKEND = ROOT / "backend"
BACKEND_PYTHON = BACKEND / "venv" / "Scripts" / "python.exe"
PERF_PYTHON = PERF / ".venv" / "Scripts" / "python.exe"
LOCAL_DIR = PERF / ".local"
RESULTS = PERF / "results"
API_HOST = "127.0.0.1"
API_PORT = 18111
REDIS_HOST = "127.0.0.1"
REDIS_PORT = 16379
REDIS_DB = 14
MAX_USERS = 100


def require_loopback_database(raw_url: str, database: str) -> str:
    if not database.startswith("sqms_test_perf_") or not database.replace("_", "").isalnum():
        raise SystemExit("Refusing: database must use the sqms_test_perf_* naming convention.")
    configured = make_url(raw_url)
    if configured.host not in {"localhost", "127.0.0.1", "::1"}:
        raise SystemExit("Refusing: performance runs only support a loopback PostgreSQL server.")
    return configured.set(database=database).render_as_string(hide_password=False)


def read_environment(database: str) -> dict[str, str]:
    values = dotenv_values(BACKEND / ".env")
    source_url = os.environ.get("DATABASE_URL") or values.get("DATABASE_URL")
    if not source_url:
        raise SystemExit("DATABASE_URL is not configured in the environment or backend/.env.")
    env = os.environ.copy()
    env.update({key: str(value) for key, value in values.items() if value is not None})
    env.update(os.environ)
    env["DATABASE_URL"] = require_loopback_database(source_url, database)
    env["SQMS_PERF_DATABASE"] = database
    env["DEBUG"] = "False"
    env["ENVIRONMENT"] = "performance"
    env["RATE_LIMIT_ENABLED"] = "True"
    env["REDIS_URL"] = os.environ.get("SQMS_PERF_REDIS_URL", f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}")
    env["SQMS_PERF_BASE_URL"] = f"http://{API_HOST}:{API_PORT}"
    env["SQMS_PERF_RESULTS_DIR"] = str(RESULTS)
    env["SQMS_PERF_WEIGHT_CUSTOMER"] = env.get("SQMS_PERF_WEIGHT_CUSTOMER", "85")
    env["SQMS_PERF_WEIGHT_STAFF"] = env.get("SQMS_PERF_WEIGHT_STAFF", "10")
    env["SQMS_PERF_WEIGHT_CANTEEN_ADMIN"] = env.get("SQMS_PERF_WEIGHT_CANTEEN_ADMIN", "4")
    env["SQMS_PERF_WEIGHT_SUPER_ADMIN"] = env.get("SQMS_PERF_WEIGHT_SUPER_ADMIN", "1")
    return env


def is_port_free(host: str, port: int) -> bool:
    with socket.socket() as sock:
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


def start_memurai() -> tuple[subprocess.Popen, str]:
    exe = Path(os.environ.get("MEMURAI_EXE", r"C:\Program Files\Memurai\memurai.exe"))
    if not exe.is_file():
        raise SystemExit(f"Memurai executable not found at {exe}; no Redis service was started.")
    if not is_port_free(REDIS_HOST, REDIS_PORT):
        raise SystemExit(f"Refusing to attach to an existing process on dedicated test port {REDIS_PORT}.")
    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOCAL_DIR / "test-memurai.log"
    config_path = LOCAL_DIR / "test-memurai.conf"
    config_path.write_text(
        "\n".join((
            f'bind {REDIS_HOST}',
            f"port {REDIS_PORT}",
            "protected-mode yes",
            "databases 16",
            'save ""',
            "appendonly no",
            f'dir "{LOCAL_DIR.as_posix()}"',
            f'logfile "{log_path.as_posix()}"',
        )) + "\n",
        encoding="utf-8",
    )
    output = log_path.open("ab")
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    process = subprocess.Popen([str(exe), str(config_path)], cwd=LOCAL_DIR, stdout=output,
                               stderr=subprocess.STDOUT, creationflags=creationflags)
    output.close()
    redis_url = f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}"
    client = Redis.from_url(redis_url, socket_connect_timeout=0.5, socket_timeout=1)
    for _ in range(60):
        if process.poll() is not None:
            output.close()
            raise SystemExit("The task-owned ephemeral Memurai process exited during startup; see performance/.local/test-memurai.log.")
        try:
            client.ping()
            return process, redis_url
        except Exception:
            time.sleep(0.25)
    stop_process(process)
    output.close()
    raise SystemExit("The isolated Memurai listener did not become ready within 15 seconds.")


def stop_process(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def run_command(command: list[str], *, cwd: Path, env: dict[str, str], label: str) -> None:
    completed = subprocess.run(command, cwd=cwd, env=env, text=True, capture_output=True, timeout=300)
    if completed.returncode:
        log_path = LOCAL_DIR / f"{label}.log"
        LOCAL_DIR.mkdir(parents=True, exist_ok=True)
        combined_output = completed.stdout + "\n" + completed.stderr
        secret_url = env.get("DATABASE_URL", "")
        if secret_url:
            combined_output = combined_output.replace(secret_url, "[REDACTED_DATABASE_URL]")
        log_path.write_text(combined_output, encoding="utf-8", errors="replace")
        raise SystemExit(f"{label} exited {completed.returncode}; inspect {log_path.relative_to(ROOT)}. No credentials are printed.")
    if completed.stdout.strip():
        print(completed.stdout.strip())


def prepare_database(database: str, env: dict[str, str], run_id: str) -> None:
    run_command([str(BACKEND_PYTHON), str(PERF / "fixtures" / "create_test_database.py"), "--target", database],
                cwd=ROOT, env=env, label="create-test-database")
    run_command([str(BACKEND_PYTHON), "-m", "alembic", "-c", str(BACKEND / "alembic.ini"), "upgrade", "head"],
                cwd=BACKEND, env=env, label="performance-migrations")
    run_command([str(BACKEND_PYTHON), str(PERF / "fixtures" / "seed_data.py"), "--run-id", run_id],
                cwd=ROOT, env=env, label="performance-fixtures")


def wait_ready(base_url: str, process: subprocess.Popen, env: dict[str, str]) -> None:
    deadline = time.monotonic() + 30
    last_status = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise SystemExit("The task-owned one-worker API process exited before readiness; inspect performance/.local/api.log.")
        try:
            with urllib.request.urlopen(base_url + "/health/ready", timeout=2) as response:
                last_status = response.status
                if response.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError):
            time.sleep(0.5)
    raise SystemExit(f"API readiness did not pass within 30 seconds (last HTTP status: {last_status}).")


def run_locust(name: str, users: int, spawn_rate: float, steady_seconds: int, env: dict[str, str],
               user_classes: list[str] | None = None) -> dict:
    ramp_seconds = max(1, math.ceil(users / spawn_rate) + 3)
    total_seconds = steady_seconds + ramp_seconds
    env = env.copy()
    env["SQMS_PERF_RUN_NAME"] = name
    env["SQMS_PERF_RAMPUP_SECONDS"] = str(ramp_seconds)
    command = [
        str(PERF_PYTHON), "-m", "locust", "-f", str(PERF / "locustfile.py"),
        "--headless", "--host", f"http://{API_HOST}:{API_PORT}",
        "--users", str(users), "--spawn-rate", str(spawn_rate), "--run-time", f"{total_seconds}s",
        "--csv", str(RESULTS / name), "--csv-full-history", "--exit-code-on-error", "1",
    ]
    if user_classes:
        command.extend(user_classes)
    log_path = LOCAL_DIR / f"{name}-locust.log"
    completed = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True,
                               timeout=total_seconds + 180)
    log_path.write_text(completed.stdout + "\n" + completed.stderr, encoding="utf-8", errors="replace")
    summary_path = RESULTS / f"{name}-summary.json"
    if not summary_path.is_file():
        raise SystemExit(f"Locust did not produce its metrics summary for {name}; inspect {log_path.relative_to(ROOT)}.")
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["locust_exit_code"] = completed.returncode
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    request_metrics = summary["requests"]
    print(
        f"{name}: configured_users={users}; "
        f"requests={request_metrics['total']}; failures={request_metrics['unexpected_failures']}; "
        f"RPS={request_metrics['requests_per_second']}; p95={request_metrics['p95_ms']}ms; "
        f"committed_orders={request_metrics['committed_orders']}; "
        f"steady_state_estimate={summary['steady_state_seconds_estimate']}s"
    )
    if completed.returncode != 0:
        print(f"Locust exited {completed.returncode}; retained results at {log_path.relative_to(ROOT)}.")
    return summary


def run_integrity(env: dict[str, str]) -> int:
    completed = subprocess.run([str(BACKEND_PYTHON), str(PERF / "validation" / "verify_integrity.py")],
                                cwd=ROOT, env=env, text=True, capture_output=True, timeout=120)
    if completed.stdout.strip():
        print(completed.stdout.strip())
    if completed.stderr.strip():
        print("Integrity check stderr was recorded (see process output).")
    return completed.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description="Run isolated SQMS Locust smoke and baseline workloads.")
    parser.add_argument("--database", default=os.environ.get("SQMS_PERF_DATABASE", "sqms_test_perf_20261202"))
    parser.add_argument("--only", choices=("all", "smoke", "A", "B", "C"), default="all")
    parser.add_argument("--reuse", action="store_true", help="Reuse an existing seeded perf DB and private fixture manifest.")
    parser.add_argument("--prepare-only", action="store_true", help="Create the fresh perf DB, migrate it and seed fixtures, then stop.")
    parser.add_argument("--dashboard", action="store_true", help="Start Locust web UI with the isolated API and Redis test processes.")
    args = parser.parse_args()
    if not BACKEND_PYTHON.is_file() or not PERF_PYTHON.is_file():
        raise SystemExit("Required isolated Python environments are missing. See performance/README.md setup commands.")
    database = args.database
    if not database.startswith("sqms_test_perf_"):
        raise SystemExit("Refusing: use a dedicated sqms_test_perf_* database.")
    env = read_environment(database)
    fixture_path = PERF / ".local" / "perf_fixtures.json"
    run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    if args.reuse:
        if not fixture_path.is_file():
            raise SystemExit("No private fixture manifest exists to reuse.")
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        if fixture.get("database") != database:
            raise SystemExit("The private fixture manifest belongs to a different database.")
        run_id = fixture["run_id"]
    else:
        prepare_database(database, env, run_id)
    if args.prepare_only:
        print(f"Prepared {database}; no workload was run.")
        return 0

    Redis.from_url(env["REDIS_URL"], socket_connect_timeout=1, socket_timeout=1).ping()
    print(f"Verified Redis PING at {env['REDIS_URL']}; database target is {database}; rate limiting enabled={env['RATE_LIMIT_ENABLED']}.")
    if not is_port_free(API_HOST, API_PORT):
        raise SystemExit(f"Refusing: test API port {API_PORT} is already in use.")
    if not is_port_free(REDIS_HOST, REDIS_PORT):
        raise SystemExit(f"Refusing: dedicated test Redis port {REDIS_PORT} is already in use.")

    RESULTS.mkdir(parents=True, exist_ok=True)
    LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    redis_process = None
    api_process = None
    api_log = (LOCAL_DIR / "api.log").open("ab")
    try:
        redis_url = env["REDIS_URL"]
        # Verify the isolated Redis before starting any load; the application
        # keeps the configured shared rate limiter enabled and fail-closed.
        Redis.from_url(redis_url, socket_connect_timeout=1, socket_timeout=1).ping()
        api_command = [str(BACKEND_PYTHON), "-m", "uvicorn", "app.main:app",
                       "--host", API_HOST, "--port", str(API_PORT), "--workers", "1"]
        api_process = subprocess.Popen(api_command, cwd=BACKEND, env=env, stdout=api_log,
                                       stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        wait_ready(env["SQMS_PERF_BASE_URL"], api_process, env)
        print(f"Benchmark API ready at {env['SQMS_PERF_BASE_URL']} (one Uvicorn worker; rate limits enabled).")

        if args.dashboard:
            web_port = int(env.get("SQMS_PERF_WEB_PORT", "18089"))
            if not is_port_free("127.0.0.1", web_port):
                raise SystemExit(f"Refusing: Locust dashboard port {web_port} is already in use.")
            dashboard_name = f"{run_id}-dashboard-{datetime.now().strftime('%H%M%S')}"
            env["SQMS_PERF_RUN_NAME"] = dashboard_name
            env["SQMS_PERF_RAMPUP_SECONDS"] = "0"
            command = [str(PERF_PYTHON), "-m", "locust", "-f", str(PERF / "locustfile.py"),
                       "--host", f"http://{API_HOST}:{API_PORT}", "--web-host", "127.0.0.1",
                       "--web-port", str(web_port), "--class-picker", "--csv", str(RESULTS / dashboard_name), "--csv-full-history"]
            dashboard_log = (LOCAL_DIR / "locust-dashboard.log").open("ab")
            locust_process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=dashboard_log,
                                              stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            print(f"Locust dashboard: http://127.0.0.1:{web_port} (Ctrl+C in this terminal stops only task-owned processes).")
            try:
                locust_process.wait()
            except KeyboardInterrupt:
                stop_process(locust_process)
            finally:
                dashboard_log.close()
            return 0

        summaries = []
        smoke_cases = [
            ("CustomerUser", "customer"),
            ("StaffUser", "staff"),
            ("CanteenAdminUser", "canteen-admin"),
            ("SuperAdminUser", "super-admin"),
        ]
        if args.only in ("all", "smoke"):
            for class_name, label in smoke_cases:
                summary = run_locust(f"{run_id}-smoke-{label}", 1, 1, 10, env, [class_name])
                summaries.append(summary)
                if summary.get("locust_exit_code") != 0 or summary["requests"]["unexpected_failures"] or summary["requests"]["total"] < 1:
                    print(f"Stopping after failed smoke case '{label}'; higher loads were not run.")
                    return run_integrity(env) or 1

        plans = {
            "A": (10, 2, 60),
            "B": (50, 5, 120),
            "C": (100, 5, 180),
        }
        selected = [key for key in ("A", "B", "C") if args.only in ("all", key)]
        prior_summary = summaries[-1] if summaries else None
        for key in selected:
            users, spawn_rate, steady_seconds = plans[key]
            summary = run_locust(f"{run_id}-test-{key}-{users}users", users, spawn_rate, steady_seconds, env)
            summaries.append(summary)
            if summary.get("locust_exit_code") != 0 or summary["requests"]["unexpected_failures"]:
                print(f"Stopping after Test {key} failures or Locust error; higher loads were not run.")
                break
            with urllib.request.urlopen(env["SQMS_PERF_BASE_URL"] + "/health/ready", timeout=5) as response:
                if response.status != 200 or api_process.poll() is not None:
                    print(f"Stopping after Test {key}: API readiness failed; higher loads were not run.")
                    break
            prior_summary = summary

        integrity_code = run_integrity(env)
        return integrity_code
    finally:
        stop_process(api_process)
        api_log.close()
        stop_process(redis_process)


if __name__ == "__main__":
    raise SystemExit(main())
