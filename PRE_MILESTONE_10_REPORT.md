# SQMS Pre-Milestone 10 Closure Report

> Historical pre-Milestone 10 checkpoint. Milestone 10 was authorized afterward; current implementation and Stage 10.7 acceptance status are recorded in `MILESTONE_10.md` and `STAGE_10_7_REPORT.md`.

**Assessment date:** 2026-12-01 (Asia/Kolkata)
**Starting checkpoint:** `eff80b7` (`Close targeted pre-M10 verification gates`)
**Scope:** authorized pre-M10 verification and remediation only. No Milestone 10 feature work has started.

## Verified continuation work

- **G09:** `backend/test_stage7_order_creation.py` now exercises checkout-first and update-first interleavings for item availability and category activation. The targeted run passed with 23 `[PASS]` markers and zero failures. When checkout locks first it commits against the available state before the catalog update; when unavailability/deactivation commits first checkout rejects the full order without allocating a token or persisting an order.
- **G10:** reconciled against the existing successful Gate 16 two-worker evidence (19 live assertions). It covers revocation propagation, REST denial, socket closure, reconnect revalidation, cross-worker event isolation and retention of unrelated valid assignments. The Gate 16 harness was not repeated.
- **G18:** `backend/test_stage10_rate_limit_policy.py` passed 8/8, including fail-closed WebSocket behavior before ticket consumption. Live outage checks against the isolated, non-persistent Redis-compatible service returned HTTP 503 with `Retry-After: 5` for login (three attempts), authenticated reads, order creation and administrator mutation. With a valid WebSocket ticket, the application selected its 1013 pre-accept close path; the ASGI client observed HTTP 403 handshake refusal because no socket was established. The API contract records this transport behavior. Live shared-worker quota evidence remains the previously verified Gate 16 result; it was not repeated.
- **G18 capacity:** workload-dependent capacity validation is retained as a production release requirement. No traffic estimates were invented; expected active users, bursts, shared-network populations, retry/reconnect behavior, admin bulk activity, worker count and Redis throughput/latency are not yet supplied.
- **G04/G06/G11 browser acceptance:** the user reported all 26 isolated manual checks passed: customer workflow 3/3, price reconfirmation 6/6, staff workflow 6/6, administrator CRUD 7/7, and authorization/isolation 4/4. This is recorded as user-performed evidence; the agent could not independently capture the browser because the native Computer Use pipe was unavailable. The test-only `sqms_test_qa_20261201` database and its acceptance records are retained. The task-owned QA API/frontend processes were stopped; no test database was dropped or cleaned.
- **G19:** target-specific deployment verification is formally deferred to production release and remains **BLOCKED**. Its acceptance requirements remain in `VERIFICATION_GATES.md`; no target or external infrastructure is approved.
- **G15:** the user approved the indeterminate-impact disposition below for Milestone 10 entry. G15 is satisfied for development entry by that disposition; the underlying operator incident remains open for future evidence. All potentially affected records remain preserved, with no cleanup or remediation authorized.

## Regression and build evidence retained

| Check | Evidence |
|---|---|
| Full standard regression | Historical latest full run at `c6529ad`: **50/50 suites, 1,233 passed checks, zero failures, exit 0** against the isolated test DB/API. Not repeated because this continuation changed only the targeted backend concurrency/WebSocket behavior and its targeted suites passed; the user's instruction was to repeat full regression only if required by relevant integration changes. |
| G09 targeted | `backend/venv/Scripts/python.exe -u test_stage7_order_creation.py` from `backend/`: exit 0, 23 pass markers, zero failures. |
| G18 deterministic targeted | `backend/venv/Scripts/python.exe -u test_stage10_rate_limit_policy.py`: exit 0, 8/8. |
| G18 healthy WebSocket targeted | `backend/test_stage9_10_websocket_security.py` against the isolated DB/API and loopback Redis: exit 0, 16/16; one existing deprecation warning. |
| G18 live outage | HTTP outcomes and WebSocket handshake behavior are recorded above and in `VERIFICATION_GATES.md`. All task-owned API/Redis processes were stopped. |
| Gate 16 / G10 live | Existing successful two-worker run: 19/19 live assertions. Not repeated. |
| Production build | Prior successful isolated Vite build remains applicable: exit 0, 100 modules, 516.95 kB minified chunk warning. No frontend/build inputs changed. |

The earlier 48-suite/1,212-check result remains historical and is not substituted for the current 50-suite baseline.

## G15: pre-existing API incident and operator procedure

An earlier regression attempt sent test requests to a pre-existing API at `127.0.0.1:8000` before the isolated-target guard existed. The available evidence does not identify which requests completed, their bodies/fixture IDs, or the database behind that service. The port currently has no listener, and process/history metadata could not be recovered. Current project configuration is a lead only: `frontend/.env` points to `127.0.0.1:8000` (current file timestamp 2026-11-28 12:51 UTC); `backend/.env` points to `sqms_db` on localhost PostgreSQL (current file timestamp 2026-11-27 13:35 UTC). `sqms_db` exists in the current PostgreSQL cluster (reported size 13,866,687 bytes), but no evidence proves the former API loaded that backend configuration. The G15 investigation did not query or modify `sqms_db`. Twenty-two historical scripts used that hard-coded API base:

`test_stage9_10_admin_flow.py`, `test_stage9_10_admin_mutation_concurrency.py`, `test_stage9_10_assignment_scope.py`, `test_stage9_10_cart_revalidation_pagination.py`, `test_stage9_10_category_management.py`, `test_stage9_10_counter_management.py`, `test_stage9_10_deactivation_lifecycle.py`, `test_stage9_10_full_workflow.py`, `test_stage9_10_menu_customer_integration.py`, `test_stage9_10_menu_management.py`, `test_stage9_10_order_mutation_integrity.py`, `test_stage9_10_pagination.py`, `test_stage9_10_security_matrix.py`, `test_stage9_10_session_concurrency.py`, `test_stage9_10_session_customer_staff_integration.py`, `test_stage9_10_session_management.py`, `test_stage9_10_staff_candidates.py`, `test_stage9_10_staff_management.py`, `test_stage9_10_staff_permission_lifecycle.py`, `test_stage9_10_websocket_security.py`, `test_stage9_9_gap_closure.py`, and `test_stage9_9_staff_flow.py`.

Operator investigation, read-only:

1. Identify the former API process and its database/cluster from service or IDE launch configuration, environment references, connection logs and audit records. Do not expose credentials in notes.
2. Establish the incident time window from available shell/IDE/API logs and correlate it with the listed suites and database audit/backup records.
3. On the identified database only, use read-only queries to search for likely synthetic fixture names/IDs and timestamps associated with those workflows. Preserve query output and relevant backup/audit evidence.
4. Report records confirmed changed, confirmed unaffected, and still unknown, with the evidence source for each finding.
5. Do not delete, update, reset, restore over, or otherwise remediate records. Any remediation requires a separate reviewed and explicitly approved plan. Keep G15 open until sufficient evidence or an explicitly approved disposition exists.

No cleanup or further request against the former service was performed in this continuation. Potentially affected data remains the user/account and assignment, canteen/counter, category/menu, session, order/token and order-status/history records touched by those suites; exact records are unknown.

**Approved disposition (user approval, 2026-12-01):** classify the incident impact as indeterminate; retain `sqms_db` only as a candidate target; make no claim that existing data was unaffected; preserve all records and backups; authorize no cleanup or remediation. G15 is marked `PASS (approved indeterminate-impact disposition)` for Milestone 10 entry. The underlying operator incident remains open for later evidence; this disposition is not a finding that data was unaffected.

## Gate and readiness assessment

- **Verified for development:** G09, G10, G18; previously completed Gate 16/G16 evidence is retained.
- **User-reported browser acceptance:** G04, G06 and G11 passed for the reported 26 checks; detailed counts are recorded above and in `VERIFICATION_GATES.md`.
- **Open incident:** G15's development-entry gate is satisfied by the approved disposition above; the incident itself remains open with unknown impact.
- **Production only:** G19 remains blocked by explicit deferral to the production release milestone. G18 workload/capacity assessment also remains a production release requirement.

### Milestone 10 development readiness: READY for Stage 10.1

G04/G06/G11 passed based on the user's reported manual results. G09, G10 and G18 development evidence is retained. G15 is satisfied for development entry by the user's explicit disposition approval; its underlying incident remains open, and no potentially affected database record may be altered or deleted.

The user authorized proceeding to Stage 10.1 after these prerequisites were satisfied. This readiness checkpoint does not authorize implementation of later stages.

### Production release readiness: BLOCKED

G19 remains blocked until a deployment target is approved and its target-specific HTTPS/TLS, environment/secrets, CORS/security headers, health/readiness, structured logging, backup/restore, capacity and live security acceptance checks pass. Review G18 thresholds against measured workload and Redis capacity; required traffic assumptions are currently missing. No hosting purchase, deployment, or external infrastructure change is authorized.

**No Milestone 10 implementation has started.** Detailed gate statuses and evidence remain in `VERIFICATION_GATES.md`.
