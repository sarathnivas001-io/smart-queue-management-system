# SQMS Pre-Milestone 10 Closure Report

**Assessment date:** 2026-12-01 (Asia/Kolkata)
**Readiness:** **NOT READY**
**Closure commit:** `4e1d484` (`Close approved pre-Milestone 10 remediation`), locally committed after `1847c07`; no remote operation was performed.
**Scope:** authorized pre-M10 policies and verification only. No Milestone 10 feature implementation has started.

## Work completed

- **G09 checkout policy:** Request lines include required `confirmed_unit_price`; server compares against locked authoritative menu prices, rejects changed prices or unavailable items/categories with structured 409 responses, and validates all lines before token allocation. Menu/category rows lock in deterministic ID order. Atomic order/item snapshots, Decimal totals, rollback and idempotent replay are preserved. Cart UI displays updated conflict information and requires an affirmative resubmission.
- **G10 assignment revocation:** Post-commit assignment changes publish `assignment.revoked`; workers close affected user sockets. Staff event delivery checks current database assignment scope, reconnect requires active assignment, and REST role/scope queries are current. Unrelated assignment and history regressions remain in the suite.
- **G18 rate limiting:** Redis-backed atomic sliding window defaults match the approved 5 login, 10 refresh (dormant), 10 order, 120 authenticated read, 30 admin mutation, and 10 WebSocket attempts per minute. HTTP limits return 429/Retry-After; Redis errors fail closed with 503/Retry-After; WebSockets reject with 1013. Account/user keys are hashed, forwarded client IPs are used only from configured trusted proxies, and same-key idempotent retries do not consume extra order quota.
- **Contracts and safety:** `docs/API_CONTRACT.md` records all 31 HTTP OpenAPI paths and current G09/G10/G18 semantics. Runner now rejects an unqualified/non-test DB and missing/default-port API URL. Legacy API scripts use explicit isolated API configuration.
- **Production-readiness controls:** Local production settings validation, trusted hosts/proxies, security headers, health/readiness behavior and provider-independent deployment specification are present. No target-specific certification is claimed.
- **Workflow guidance:** `AGENTS.md` now directs task-scoped inspection, reuse of unchanged verified evidence, targeted verification per change, full regression only at closure/significant integration/explicit request, relevant browser/Redis checks, bounded timeouts and concise records. Mandatory security and acceptance gates remain unchanged.
- **Documentation:** AGENTS.md, PROGRESS.md, DECISIONS.md, VERIFICATION_GATES.md, this report, API contract, changelog, project context and roadmap reflect current evidence.

## Current verification evidence

| Check | Current result |
|---|---|
| Full standard regression | `python backend/run_all_tests.py`: exit 1; 47/50 suites; 1,207 passed checks; 12 failed checks; 106.1 seconds. Explicit DB `sqms_test_codex_20261130`; owned API `http://127.0.0.1:18101/api/v1`; UTF-8. |
| Failed suites | `test_stage9_9_gap_closure.py` (5 Redis Pub/Sub event assertions); `test_stage9_10_staff_permission_lifecycle.py` (4 WebSocket event assertions); `test_stage9_10_websocket_security.py` (3 event-stream/isolation assertions). REST revocation and other checks pass. These failures are visible and not waived. |
| G18 deterministic tests | `backend/test_stage10_rate_limit_policy.py`: 7/7 pass with fake Redis, covering thresholds, concurrency, idempotent replay, key privacy, proxy identity, Redis outage response and production config validation. No live shared-worker evidence. |
| Frontend regressions | Included in full run: pagination 19/19; amount fields 5/5; admin menu contract 3/3; tracking lookup 7/7; price confirmation 4/4. |
| Production frontend build | `npm.cmd run build -- --outDir .build-pre-m10-closure`: exit 0; 100 modules; 516.95 kB minified JS chunk warning. Initial sandbox attempt was denied reading Vite/esbuild files; user approved elevated retry. |
| API contract inventory | 31/31 OpenAPI HTTP path templates represented; route/client method scan found no missing `canteenService` or `orderService` export. |
| G16 live Redis | Current two-worker harness with new G10/G18 assertions was not run because the user explicitly selected “Skip live Redis verification.” Prior Gate 16 success on isolated Memurai is historical evidence from before these additions. Existing Memurai service/data were not modified. |
| Browser acceptance | Browser control host unavailable; Brave had only a New Tab and no authenticated QA session. Prior November browser scenarios are historical; no admin CRUD mutations or post-G09 confirmation were submitted in this closure. |
| Local runtime cleanup | The API process launched for this run on port 18101 was stopped. No current test/build process is pending. |

The historical 48-suite/1,212-check pass and prior Gate 16 live result are retained as baseline evidence. They do not cover the later G09/G10/G18 work or replace the current 47/50 result.

## Data-isolation incident

Before the explicit test-target guard was added, one earlier regression attempt sent HTTP test requests to a pre-existing service on `127.0.0.1:8000`. The service's configured database could not be established, so those requests may have changed application data. The service was not stopped, cleaned, reset or queried further. We cannot claim the development database was untouched over the whole work period. The later full run used only the isolated test DB and port 18101. G15 remains partial pending operator review of the pre-existing service/database.

## Gate assessment

- **PASS:** G02, G03, G07, G08, G12, G13, G14, G17.
- **PARTIAL:** G01, G04, G05, G06, G09, G10, G11, G15, G16, G18.
- **BLOCKED:** G19 (no approved deployment target and no target-specific live checks).
- The detailed evidence and outstanding requirements are in `VERIFICATION_GATES.md`.

## Remaining mandatory prerequisites

1. Operator review of the pre-existing port-8000 API/database and whether test-created data needs safe remediation.
2. Restore browser automation/access and authenticated isolated QA sessions; complete customer/staff acceptance and administrator create/read/update/soft-deactivate, validation, authorization, and resource-isolation submissions. Recheck G09 price-conflict display/reconfirmation.
3. Run the current Gate 16 harness and full regression using a working, isolated, loopback Redis-compatible instance. Verify G10 revocation races and G18 shared quotas/outage behavior; resolve any failures.
4. Review G18 limits against measured peak-hour traffic; no traffic/capacity data is available.
5. Complete local G19 checks that do not require a target. For G19 PASS, approve a deployment target and execute target-specific TLS, backup/restore, secrets, capacity and security checks.
6. Preserve the local-only commit. Do not include generated output or private environment files, and do not perform remote Git operations.

**Conclusion:** SQMS is not ready to start Milestone 10. Do not begin Milestone 10 until all mandatory prerequisites are satisfied and the gate ledger is updated with evidence.
