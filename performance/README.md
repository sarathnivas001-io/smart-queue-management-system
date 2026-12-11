# SQMS Performance Workloads

This directory contains isolated performance harnesses for Stages 11.1?11.5. The harness does not add backend dependencies or access the development database; rate limiting stays enabled. All database commands require an explicitly named `sqms_test_perf_*` database on loopback PostgreSQL. Stage 11.5 found 108 changed original order records because the legacy Locust fixture shared active sessions with historical orders and staff fulfillment advanced the queue before validating an owned target. Customer order creation and staff fulfillment now fail closed without dedicated run ownership metadata. `performance/fixtures/seed_owned_run.py` creates dedicated canteen, counter, session and role fixtures in an existing isolated performance database. The WebSocket auth handler now releases its database session before the long-lived receive loop. The incident and qualified results are in `STAGE_11_5_REPORT.md` and `MILESTONE_11_FINAL_REPORT.md`.

## Environment and installation

Measured on 2026-12-02: Windows x64 (kernel `10.0.26300`), Intel Core i5-1340P with 16 logical processors, 15.6 GiB RAM, Python 3.11.9 in `backend/venv`, PostgreSQL 18.6 (`localhost:5432`, application `.env` points to `sqms_db`; that database was not accessed), PostgreSQL `max_connections=100`. The application pool is `pool_size=5`, `max_overflow=10`, `pool_timeout=30s`, `pool_recycle=1800s`, `pool_pre_ping=true`. The task-owned benchmark API runs Uvicorn with one non-reloading worker. Exact measurements and check outcomes are in `STAGE_11_1_REPORT.md`.

Locust is pinned to 2.47.0 in `requirements.txt` and installed only in `performance/.venv`:

```powershell
python backend\venv\Scripts\python.exe -m venv performance\.venv
performance\.venv\Scripts\python.exe -m pip install -r performance\requirements.txt
performance\.venv\Scripts\python.exe -m locust --version
```

The project backend virtual environment is a separate prerequisite and is not modified by the Locust install.

## Isolated database, fixtures and smoke tests

The single-run command creates a fresh `sqms_test_perf_*` database, applies the existing Alembic migrations, seeds unique synthetic users/catalog/session fixtures, starts a loopback-only Memurai process on port 16379 / logical DB14, starts one Uvicorn worker on port 18111, then runs four role smoke checks and Tests A/B/C. It refuses to reuse an existing database unless `--reuse` is explicitly selected, and it never drops a database or resets a schema.

```powershell
backend\venv\Scripts\python.exe performance\run_baselines.py --database sqms_test_perf_20261202
```

To prepare a database and fixtures without launching traffic:

```powershell
backend\venv\Scripts\python.exe performance\run_baselines.py --database sqms_test_perf_20261202 --prepare-only
```

To run one test against an already-prepared fixture database:

```powershell
backend\venv\Scripts\python.exe performance\run_baselines.py --database sqms_test_perf_20261202 --reuse --only B
```

Use a new database name for an independent measurement. Reuse is explicit because its orders and tokens remain in that isolated database. The fixture manifest and its randomly generated password are stored under ignored `performance/.local/`; credentials are never printed, committed, or embedded in Locust source. Workload HTTP requests use the normal login, bearer-token, role and assignment authorization paths.

Each simulated user binds to a distinct loopback TCP source address in `127.0.0.0/8`. This preserves the enabled per-IP login limiter while representing separate virtual clients; per-account limits remain active. It does not measure the shared-IP/NAT login case. No forwarded-IP headers are trusted or used.

Memurai is not started as a Windows service. The harness launches the installed executable as a task-owned process bound to `127.0.0.1:16379`, with persistence disabled and logical DB14 dedicated to the run. It refuses to attach if the port is already occupied and never flushes a Redis database. The process is stopped when the harness exits.

## Workload and results

Default Locust role weights are Customer 85, Staff 10, Canteen Admin 4 and Super Admin 1; they are relative weights, not observed production traffic. Override them with `SQMS_PERF_WEIGHT_CUSTOMER`, `SQMS_PERF_WEIGHT_STAFF`, `SQMS_PERF_WEIGHT_CANTEEN_ADMIN` and `SQMS_PERF_WEIGHT_SUPER_ADMIN`. Think time defaults to 2–4 seconds and is configurable through `SQMS_PERF_THINK_TIME_MIN` and `SQMS_PERF_THINK_TIME_MAX`.

Tests run after smoke checks:

| Test | Users | Spawn rate | Steady-state target |
|---|---:|---:|---:|
| A | 10 | 2/sec | 60 sec |
| B | 50 | 5/sec | 120 sec |
| C | 100 | 5/sec | 180 sec |

The runner adds ramp-up time to the requested steady-state interval and records actual duration and the steady-state estimate. It stops advancing to larger tests after an unexpected request failure or failed health check. Locust CSV request, failure, exception and history exports plus per-endpoint JSON response metrics are written to `performance/results/`. The JSON summary records actual users started per role, total/success/failed requests, expected business conflicts separately, RPS, successful committed orders/sec, min/median/P95/P99/max latency, and host/API/PostgreSQL CPU and memory samples when available. Staff sessions are isolated by counter; staff uses the serving token returned by the queue and applies only legal order transitions. Canteen Admin and Super Admin traffic is read-oriented.

Run the Locust web dashboard against an already prepared test database:

```powershell
backend\venv\Scripts\python.exe performance\run_baselines.py --database sqms_test_perf_20261202 --reuse --dashboard
```

Open `http://127.0.0.1:18089`. Configure users, spawn rate and duration in Locust. Set `SQMS_PERF_WEB_PORT` to choose another free loopback port.

## Integrity and cleanup

After baseline runs, the runner queries the authoritative PostgreSQL database for duplicate session tokens, duplicate idempotency keys, orphaned order items, order-total or line-subtotal mismatches, cross-counter/canteen item ownership mismatches, multiple active sessions per counter, and unfinished orders in closed sessions. Evidence is saved as `performance/results/<database>-integrity.json`.

Cleanup is dry-run by default and requires the exact matching performance database and fixture manifest:

```powershell
backend\venv\Scripts\python.exe performance\fixtures\cleanup.py
backend\venv\Scripts\python.exe performance\fixtures\cleanup.py --execute
```

`--execute` deletes only the manifest's synthetic users/resources and their session orders/items. It does not drop the database or schema. Review the dry-run counts before choosing `--execute`.

## Limitations

- Local single-worker latency and throughput are environment baselines, not production capacity claims. The workload does not test multi-worker WebSocket fanout or Redis Pub/Sub under load; prior Stage 10 multi-process evidence is reported separately.
- The current environment has no Docker CLI/engine, and the installed Memurai Windows service is stopped. Stage 11.1 uses a separate ephemeral local Memurai process for enabled Redis rate limiting and Pub/Sub initialization.
- The request paths and schemas were checked against `docs/API_CONTRACT.md` and the current FastAPI OpenAPI output. There is no separate aggregate Canteen Admin overview route; that scenario composes existing scoped reads.
- No application performance changes are made before measuring. No benchmark failure is hidden or interpreted as a passing capacity claim.
