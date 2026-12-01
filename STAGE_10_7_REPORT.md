# Stage 10.7 — Integration and security verification

**Date:** 2026-12-01 (Asia/Kolkata)  
**Status:** Partial. Implementation through Stage 10.6 is committed. The final isolated regression and production build passed; new browser acceptance and one added live cross-worker account-status socket assertion remain unverified because the isolated QA database and Redis-compatible listener were unavailable during the 2026-12-01 continuation attempt.

## Integration evidence

- Isolated database: `sqms_test_codex_20261130`. A read-only connection verified the target before testing. Its Alembic revision was `2c9e78f1a45b`; only this test database was upgraded to `4e2d91b6a701` (the privileged audit log migration). The development database `sqms_db` was not queried or modified.
- Owned API: `http://127.0.0.1:18101/api/v1`, connected only to the isolated test database. For the standard regression and its in-process ASGI tests, `RATE_LIMIT_ENABLED=false` was set only in that isolated test process/API; shared enforcement remains covered by existing deterministic and live evidence. The task-owned API was stopped afterward.
- Final standard regression: `backend/venv/Scripts/python.exe backend/run_all_tests.py`; 59/59 suites, 1,277 checks passed, zero failed, exit 0, 236.3 seconds. The runner applied a 180-second timeout per suite and the outer invocation had a 20-minute timeout. UTF-8 output was enabled.
- Relevant targeted checks after correcting integration issues: Stage 9 admin workflow 44/44; order mutation integrity 23/23; staff permission lifecycle 44/44 including isolated audit cleanup; Super Admin dashboard 7/7; order-tracking frontend contract 7/7. Stage 10.5 assignment governance 4/4 and Stage 10.6 global-user governance 3/3 are included in the final regression.
- API contract inspection: `app.openapi()` reports 39 HTTP path templates; `docs/API_CONTRACT.md` is reconciled.
- Production build: `npm.cmd run build -- --outDir <unique temp directory>`; exit 0, 104 modules transformed. The 539.11 kB minified JS chunk exceeds Vite's 500 kB warning threshold. Output stayed outside the repository. No generated build files were added.
- Existing pre-M10 evidence is preserved, including Gate 16's 19/19 live Redis assertions, G18 outage and rate-limit evidence, the approved G15 indeterminate-impact disposition, and user-reported 26/26 pre-M10 browser checks.

## Defects corrected during closure

- Restored the `datetime` import used by the Super Admin dashboard, exposed by its regression suite.
- Removed a duplicate `updateCanteen` export that prevented frontend module loading.
- Updated two older lifecycle/integrity suites to expect the approved HTTP 409 deactivation conflict while active sessions or outstanding orders remain.
- Updated isolated permission-test teardown to remove only that test's audit rows before deleting its synthetic actor accounts; the audit records' restrictive actor foreign key remains intact.
- Applied the pending audit migration to the isolated test database so Alembic's schema check could run at head.

## Remaining acceptance

- **Browser:** New Stage 10.2–10.6 Super Admin browser workflows were not verified. Computer Use native pipe initialization failed because the native pipe was unavailable. No browser action or QA data mutation occurred. A manual Super Admin browser session is required to verify dashboard rendering/refresh, canteen create/edit/deactivate conflicts, role/status filters and mutations, administrator assignment/revocation, confirmation/error states and authorization/resource isolation. The agent did not leave a frontend/API server running; use an isolated QA environment connected to a disposable `sqms_test_*` database.
- **Live account-status WebSocket invalidation:** The optional two-worker harness now includes an assertion that deactivating a user closes that user's socket on the other worker and rejects subsequent REST authorization. This new assertion was not executed. The existing Memurai service is still stopped. A temporary no-persistence config was tried on loopback `127.0.0.1:16437`/DB14, but the existing binary did not bind the port. The temporary Memurai process was stopped; no service, installed configuration or system-wide setting was changed. To finish, launch the existing binary elevated with the temporary config (or provide another isolated Redis-compatible listener), then run `backend/run_all_tests.py --include-infra` with the test DB and `REDIS_URL=redis://127.0.0.1:16437/14`.
- **Browser completion is still required** to claim Stage 10.7 acceptance. Do not begin Milestone 11 until the browser and live socket checks are completed or explicitly dispositioned.

## Continuation attempt (2026-12-01)

- The native computer-use controller initialized and returned the existing Brave window. Brave was on its new-tab page; no SQMS page, login, or browser workflow was exercised.
- A bounded connection attempt to the retained isolated QA database `sqms_test_qa_20261201` timed out. No SQL query or mutation was completed. The development database `sqms_db` was not accessed.
- Bounded loopback probes found no listener on `127.0.0.1:16437` (Redis-compatible listener), `127.0.0.1:18101` (task API), or `127.0.0.1:5173` / `:5175` (frontend candidate ports). No Redis/Memurai process was found. Querying the installed service state returned a Windows CIM access error; no service state was changed.
- Consequently, neither Stage 10 Super Admin browser acceptance nor the new live cross-worker account-status invalidation assertion was run. There were no acceptance pass/fail results, and no QA records were modified.
- Exact blocker: the preserved QA database endpoint did not accept a connection before timeout, so an isolated API could not be started; the Redis-compatible test listener and task-owned API/frontend were also absent. Required next step is restoring access to the existing isolated QA DB and providing an isolated Redis-compatible listener, then rerunning both acceptance checks. Do not substitute the development DB or change the installed Memurai service state.
- Milestone 11 has not started. The repository currently contains no Milestone 11 stage specification to follow; a documented scope is required after Milestone 10 acceptance.

## Deferred release requirements

- G19 remains **BLOCKED** until a production deployment target is approved and target-specific verification is performed.
- G18 peak-workload and shared-rate-limit capacity validation remains deferred to release readiness. No traffic or capacity estimate was invented.
- G15 remains at its approved indeterminate-impact development disposition. The operator incident is open; preserve every potentially affected record and do not clean up or remediate them without separate approval.
