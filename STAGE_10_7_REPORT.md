# Stage 10.7 — Integration and security verification

**Date:** 2026-12-01 (Asia/Kolkata)  
**Status:** Acceptance complete (2026-12-01). Stages 10.1–10.6, the isolated regression/build, the Super Admin browser acceptance, and the added cross-worker account-status WebSocket assertion have passing evidence. Production release readiness remains blocked by G18/G19.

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

## Stage 10.7 acceptance results (2026-12-01)

- **Isolated browser:** Used only `sqms_test_qa_20261201`, API `127.0.0.1:18102`, and frontend `127.0.0.1:5176`. The Super Admin dashboard rendered 3 canteens, 3 counters, 6 users and 2 active sessions; Refresh now advanced the snapshot timestamp. The new synthetic Super Admin account was added only to this QA database because the saved Brave session was unavailable to the browser controller.
- **Canteens:** Search found QA canteen `BQA1ECA4B02`. The UI edit saved the new location and showed a success status. A deactivation attempt displayed the active-work warning and returned HTTP 409: 1 active session and 0 outstanding orders. The canteen remained active. It and its active test session were preserved.
- **Users and assignments:** Global role/status filters returned the matching QA rows. The synthetic manager account changed CUSTOMER → CANTEEN_ADMIN → CUSTOMER; the UI showed the confirmation and success state. Its account was deactivated, appeared in the inactive filter, then was reactivated and verified Active. QA administrator and manager assignments were each created and revoked; both show Revoked. No user, assignment, audit row or canteen was deleted.
- **Authorization:** A synthetic public Customer registered and signed in. Direct navigation to `/super-admin` redirected to the Customer dashboard. The synthetic Customer and Super Admin QA accounts remain in the isolated QA database; no real account was used.
- **Focused live cross-worker status assertion:** Two separate Uvicorn workers (ports 8101 and 8102) both subscribed to a dedicated loopback channel on `127.0.0.1:16437`, logical DB14. An ephemeral, in-memory RESP listener implemented the Redis protocol subset needed for Pub/Sub; preflight publish/receive succeeded. Worker 1 deactivated a synthetic customer (HTTP 200); the event `user.privilege_changed` reached worker 2, whose socket closed with code 1008. A follow-up REST request through worker 2 returned HTTP 401. The inactive test user and resulting audit evidence were retained. The two workers and temporary listener were stopped afterward.
- **Scope of live evidence:** This was the requested focused account-status assertion. It did not rerun the broader optional Gate 16 harness, which also depends on Redis client enumeration/management commands, or re-run the prior 19/19 Gate 16 checks. The installed Memurai service state was not changed; querying the Windows service manager returned Access Denied. The temporary listener is not a full Redis server.
- **Safety:** No connection, query or mutation targeted development database `sqms_db`. No G15 potentially affected record or retained audit row was cleaned up. No remote Git operation was made.

## Continuation attempt (2026-12-01)

- The native computer-use controller initialized and returned the existing Brave window. Brave was on its new-tab page; no SQMS page, login, or browser workflow was exercised.
- A bounded connection attempt to the retained isolated QA database `sqms_test_qa_20261201` timed out. No SQL query or mutation was completed. The development database `sqms_db` was not accessed.
- Bounded loopback probes found no listener on `127.0.0.1:16437` (Redis-compatible listener), `127.0.0.1:18101` (task API), or `127.0.0.1:5173` / `:5175` (frontend candidate ports). No Redis/Memurai process was found. Querying the installed service state returned a Windows CIM access error; no service state was changed.
- Consequently, neither Stage 10 Super Admin browser acceptance nor the new live cross-worker account-status invalidation assertion was run. There were no acceptance pass/fail results, and no QA records were modified.
- Exact blocker: the preserved QA database endpoint did not accept a connection before timeout, so an isolated API could not be started; the Redis-compatible test listener and task-owned API/frontend were also absent. Required next step is restoring access to the existing isolated QA DB and providing an isolated Redis-compatible listener, then rerunning both acceptance checks. Do not substitute the development DB or change the installed Memurai service state.
- Milestone 11 has not started. The repository currently contains no Milestone 11 stage specification to follow; a documented scope is required after Milestone 10 acceptance.

## Final continuation (2026-12-01)

- The earlier continuation blocker above was resolved for the two required Stage 10.7 checks: isolated QA DB/API/frontend access was restored, browser acceptance passed, and the focused two-worker status invalidation assertion passed.
- Stage 10.7 acceptance is complete. Milestone 10 can be closed for development acceptance; G15 remains an open operator incident, G18 capacity review and G19 target-specific verification remain production release blockers.
- Milestone 11 still has no stage specification in the repository. No Milestone 11 implementation was started without a defined scope.

## Deferred release requirements

- G19 remains **BLOCKED** until a production deployment target is approved and target-specific verification is performed.
- G18 peak-workload and shared-rate-limit capacity validation remains deferred to release readiness. No traffic or capacity estimate was invented.
- G15 remains at its approved indeterminate-impact development disposition. The operator incident is open; preserve every potentially affected record and do not clean up or remediate them without separate approval.
