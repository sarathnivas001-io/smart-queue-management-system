# SQMS Pre-Milestone 10 Closure Report

**Assessment date:** 2026-12-01 (Asia/Kolkata)
**Readiness:** **NOT READY**
**Starting checkpoint:** `e9945a6` (`Record pre-M10 closure checkpoint`). This report records the follow-up verification closure; changes remain local.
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
| Full standard regression | Final `backend/venv/Scripts/python.exe backend/run_all_tests.py`: **50/50 suites; 1,233 passed checks; 0 failed; exit 0; 229.0 seconds**. Targeted `sqms_test_codex_20261130`; owned API `http://127.0.0.1:18101/api/v1`; Python child output configured UTF-8. Owned API stopped afterward. |
| Encoding rerun | Preceding full attempt: 49/50 suites, 1,220 passed checks and zero failed assertions. One suite stopped while printing a passing rupee assertion under CP1252. Process-scoped UTF-8 rerun passed. |
| Targeted G09/G10/G18 | Order creation 19/19, idempotency 21/21, cart revalidation 17/17, staff permission lifecycle 44/44, deterministic rate-limit policy 7/7. Included again in the passing full run. |
| Gate 16 live Redis | Current two-worker harness exit 0 with 19 live assertions using loopback persistence-disabled Memurai `127.0.0.1:16437`, Redis DB14 and the isolated test DB. Verifies cross-worker order event delivery/isolation, reconnect/reconciliation, ticket replay/invalid/expired/inactive rejection, assignment revocation/socket closure/REST denial/reconnect/current scope/unrelated assignment retention, plus shared read/admin/login 429 and Retry-After. Existing Memurai service/config/data unchanged. |
| G18 capacity and outage | Seven deterministic tests pass, including fail-closed fake-Redis outage behavior. Live shared quotas pass. No live Redis-outage test or measured workload profile. Peak active users, request rate, canteen order burst, NAT populations, retries/reconnects, admin bulk rate, worker count, Redis throughput and latency remain unknown. |
| Frontend regressions | Final full run: pagination 19/19; order amount fields 5/5; admin menu contract 3/3; tracking lookup 7/7; price confirmation 4/4. |
| Production frontend build | Prior approved build remains valid because no frontend or build input changed in this targeted closure. `npm.cmd run build -- --outDir .build-pre-m10-closure`: exit 0; 100 modules; 516.95 kB minified JS chunk warning. |
| Browser acceptance | Browser access host unavailable; Brave has only a New Tab. No authenticated customer/staff workflow, administrator CRUD mutation, post-G09 amount confirmation or reconfirmation was submitted. |
| API contract inventory | 31/31 OpenAPI HTTP path templates are represented; route/client scan found no missing `canteenService` or `orderService` export. |

The historical 48-suite/1,212-check pass remains labeled historical and is not used in place of the current 50-suite result.

## Data-isolation incident

Before the explicit test-target guard was added, an earlier regression attempt sent HTTP test requests to a pre-existing API on `127.0.0.1:8000`. Read-only recovery identified 22 historical test scripts hard-coded to that base, covering user/canteen/counter/staff/category/menu/session/order workflows. Available evidence does not establish which scripts or requests completed, request bodies, fixture IDs, or the service database. The port has no listener now and process/history metadata could not be read. No cleanup, reset or further request was made. G15 remains partial pending the operator identifying the service/database from configuration, logs or backup and reviewing likely fixtures read-only.

## Gate assessment

- **PASS:** G01, G02, G03, G05, G07, G08, G10, G12, G13, G14, G16, G17.
- **PARTIAL:** G04, G06, G09, G11, G15, G18.
- **BLOCKED:** G19 (no approved deployment target and no target-specific live checks).
- Detailed evidence and outstanding requirements are in `VERIFICATION_GATES.md`.

## Remaining mandatory prerequisites

1. G06/G11 browser acceptance: restore browser access and authenticated isolated QA sessions; submit customer/staff workflows, corrected order amounts and price reconfirmation, and administrator CRUD/validation/authorization/resource-isolation mutations.
2. G15 operator review: identify the former port-8000 service/database and inspect likely test fixtures read-only; no cleanup is authorized by this evidence.
3. G09: complete remaining deterministic availability/category-change interleavings and browser confirmation after final UI behavior.
4. G18: compare approved limits with measured peak-hour traffic. Required assumptions/data are missing for users, request/order bursts, NAT sharing, retries/reconnects, administrative bulk work, worker count and Redis capacity/latency. Shared live quotas passed; live outage behavior remains unverified, while deterministic fail-closed tests pass.
5. G19 stays blocked until a deployment target and target-specific actions are approved. Provider-independent readiness preparation is already recorded; no public deployment is authorized.
6. Preserve local Git history; no remote operations.

**Conclusion:** SQMS is not ready to start Milestone 10. Do not begin Milestone 10 until all mandatory prerequisites are satisfied and the gate ledger is updated with evidence.
