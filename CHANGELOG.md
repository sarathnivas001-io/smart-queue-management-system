# SQMS Changelog

This records verified workspace changes and checks, not reconstructed commits.

## 2026-12-01 — Stage 10.7 acceptance closure

- Verified the Super Admin dashboard refresh, QA canteen edit and active-session deactivation conflict, global user role/status controls, administrator assignment/revocation, and Customer denial of the Super Admin route in `sqms_test_qa_20261201`.
- Ran the focused account-status check across two separate Uvicorn workers using an ephemeral loopback Redis-protocol Pub/Sub listener. The status event reached the other worker, which closed the socket with 1008; the follow-up REST request returned 401.
- Updated the verification gates and milestone records. Milestone 10 development acceptance is complete. The broader optional Gate 16 suite was not repeated; G15 remains open, and G18/G19 production release blockers remain unchanged.
- No development database or installed Memurai service state was changed. No remote Git operation was performed.
- Milestone 11 still has no documented objective or stages; no M11 implementation began.

## 2026-12-01 — Milestone 10.1 approval reconciliation and Stage 10.2 dashboard

- Recorded the user's approved Stage 10 scope and G19 production deferral in `AGENTS.md`, `DECISIONS.md`, `MILESTONE_10.md`, and the Stage 10.1 audit. Committed documentation checkpoint `2d50bf3`.
- Replaced the static Super Admin overview with aggregate dashboard UI and added the Super Admin-only backend metrics endpoint, UTC order windows and non-payment order-value wording. No new dependency or schema migration was introduced.
- Targeted backend checks passed 7 assertions; the frontend dashboard contract check passed; Python compilation and `git diff --check` passed. The API contract now lists all 33 HTTP path templates.
- Browser acceptance could not run because the local Computer Use native pipe was unavailable. The targeted backend suite uses fake query results; live PostgreSQL metric reconciliation and browser interaction remain pending integration.
- Standard regression runner now contains 52 suites (46 backend, 6 frontend) and applies a 180-second timeout to each test process. The existing 50-suite, 1,233-check result remains historical and was not repeated at this stage.

## 2026-12-01 — Stage 10.3 canteen lifecycle

- Added global canteen search/status filters and a Super Admin canteen screen for create/edit/activate/deactivate. No permanent-delete route or control was added.
- Deactivation now conflicts while active sessions or outstanding orders exist. Canteen deactivation and service-session start serialize on the canteen row; the existing lifecycle suite now asserts a concurrent race outcome.
- Targeted fake-session lifecycle checks passed 3/3; the canteen frontend contract passed; Python compilation and whitespace checks passed. Live PostgreSQL/API and browser acceptance remain for the isolated Stage 10.7 checkpoint.
- Standard regression runner now contains 54 suites (47 backend, 7 frontend), with each child process limited to 180 seconds. The historical 50-suite run remains unchanged.

## 2026-12-01 — Stage 10.4 role governance and audit foundation

- Added recent-authenticated Super Admin role mutation, a PostgreSQL transaction advisory lock protecting the final active Super Admin, same-transaction audit records, and a read-only paginated audit endpoint.
- Added one-time operator bootstrap with explicit environment opt-in, interactive password entry, typed confirmation, and audit recording. No bootstrap action was run.
- Added cross-worker privilege-change WebSocket invalidation using the existing Redis Pub/Sub mechanism; REST and reconnect authorization remain database-backed.
- Targeted governance checks passed 6/6. Python compilation, 35-path OpenAPI inspection, Alembic offline SQL generation, and `git diff --check` passed. No live migration, existing database, or development service was changed.
- Standard regression runner now contains 55 suites (48 backend, 7 frontend); the historical 50-suite, 1,233-check pass remains unchanged.

## 2026-12-01 — Stage 10.5 canteen administrator assignment

- Added Super Admin canteen administrator listing, assignment, revocation and restoration using existing canteen-wide `MANAGER` assignments. Only active global `CANTEEN_ADMIN` accounts can hold an active assignment; no new schema or dependency was added.
- Added same-transaction audit records for assignment create/reactivate/update and used the existing cross-worker `assignment.revoked` event. The shared staff mutation routes now also enforce five-minute recent authentication for Super Admin actors, closing a bypass around the dedicated assignment endpoints.
- Added a paginated frontend workflow and route. Targeted backend checks passed 4/4, including fresh/stale/mismatched authentication, assignment audit, revocation publication and target-role validation. The frontend assignment contract passed. Python compilation passed; `app.openapi()` exposes 37 paths and `docs/API_CONTRACT.md` now records them.
- Browser acceptance and live PostgreSQL/Redis integration checks were not run; they remain for Stage 10.7. The current runner contains 57 suites (49 backend, 8 frontend); no full regression or build was repeated at this stage.

## 2026-12-01 — Stage 10.6 global user management

- Added a Super Admin-only paginated directory with name/email search, global role and active-status filters, and a minimal response schema that excludes credentials, password hashes, tokens and phone fields.
- Added audited role and account-status controls with recent authentication. Role changes and status changes share the PostgreSQL governance advisory lock; concurrent attempts cannot demote or deactivate the final active Super Admin. Status and role changes publish the existing cross-worker privilege-change event.
- Added the global user management interface with accessible filtering, confirmation prompts, pagination and visible error/success states. No deletion or impersonation path was added.
- Targeted governance checks passed 3/3; the frontend user-management contract passed; Python compilation and 39-path OpenAPI inspection passed. No live database or browser was used.
- The standard runner now contains 59 suites (50 backend, 9 frontend); full regression and production build remain for Stage 10.7.

## 2026-12-01 — Stage 10.7 integration checkpoint

- Final isolated standard regression passed 59/59 suites and 1,277 checks, with zero failures, in 236.3 seconds. The isolated test database was upgraded through the privileged audit migration; the development database was not accessed.
- Production build passed in an isolated temp directory (104 modules). The minified JS bundle is 539.11 kB and retains Vite's >500 kB chunk warning.
- Corrected a missing dashboard import and duplicate frontend service export found by the suite. Reconciled old canteen lifecycle assertions with the approved conflict-on-active-work rule and made isolated audit-test cleanup remove only its own synthetic actor records.
- Existing Gate 16 19/19 live Redis evidence, G18 outage evidence, G15 disposition and pre-M10 user-performed browser acceptance are preserved. A new cross-worker account-status socket assertion was added to the optional harness but could not be run because temporary Memurai did not bind the isolated port. The existing service remains stopped and unchanged.
- Stage 10 browser acceptance remains pending because the native browser-control pipe is unavailable. G19 target-specific deployment checks and workload-based capacity validation remain deferred to production release. Stage 10.7 is recorded as partial; no Milestone 11 work began.

## 2026-12-01 — Stage 10.7 continuation attempt

- Tried to resume Super Admin browser acceptance and the new live account-status cross-worker WebSocket assertion from checkpoint `b7d8a33`.
- The native computer-use controller worked, but Brave was on a new-tab page. The isolated QA database connection timed out; no SQL query or mutation completed and the development database was not accessed.
- No Redis-compatible listener or task API/frontend was available on the probed ports. The installed Redis/Memurai service-state query was unavailable, and no service state was changed.
- Both acceptance checks remain unverified. Updated `STAGE_10_7_REPORT.md`, `VERIFICATION_GATES.md`, `PROGRESS.md`, and `ROADMAP.md` with the evidence and exact blockers. Milestone 11 did not start.

## 2026-12-01 — Stage 10.1 audit prepared for review

- Prepared `STAGE_10_1_AUDIT.md` from the existing Super Admin frontend shell, backend routes/security dependencies, models/migrations, API contract and reusable service/UI patterns. The audit found no Super Admin global user-management API and no persisted audit-log model in the inspected backend paths.
- No application source, API behavior, schema, or dependencies changed; no tests were needed for this read-only audit.
- Stage 10.1 awaits user review/approval of product and API scope. Stage 10.2+ implementation has not started. The G19 production gate conflict recorded in the audit must be resolved before Stage 10.7.

## 2026-12-01 — User-performed browser acceptance

- The user reported 26/26 isolated manual browser checks passed: customer workflow 3/3, price reconfirmation 6/6, staff workflow 6/6, administrator CRUD 7/7, and authorization/resource isolation 4/4. These are recorded as user-performed results; the agent could not independently capture the browser session.
- G04, G06 and G11 are reconciled to PASS for the reported acceptance scope. The user approved G15's indeterminate-impact disposition for Milestone 10 entry; its underlying incident remains open and all potentially affected records remain preserved.
- The isolated QA database and its acceptance records are retained. No existing database was cleaned or modified as part of this closure. G19 remains blocked and deferred to production release; Milestone 10 has not started.

## 2026-12-01 — Approved pre-Milestone 10 policy remediation and final verification

- Updated `AGENTS.md` with task-scoped inspection, reuse of verified evidence, targeted-test/full-suite selection, bounded command timeouts, and concise checkpoint reporting while preserving all security and acceptance gates.
- Implemented approved G09 checkout price confirmation/conflict and item/category availability behavior with ordered catalog locks; implemented G10 post-commit assignment socket invalidation and staff event scope revalidation; implemented G18 shared Redis sliding-window limits and fail-closed responses. See source, tests, `DECISIONS.md` and `docs/API_CONTRACT.md`.
- Added 7 deterministic G18 tests and included the new price-confirmation regression, bringing the standard suite to 50 cases. Strengthened the runner to require a `sqms_test_*` database and explicit non-default loopback API target.
- At that checkpoint, full regression was **47/50 suites; 1,207 passed and 12 failed checks; exit 1** because the three event suites needed live Redis Pub/Sub. This was superseded by the 2026-12-01 isolated Redis and full-regression verification below; no assertions were removed or waived.
- Production build succeeded with 100 modules and the known large-chunk warning (516.95 kB minified JS).
- Browser control host was unavailable, so there is no current CRUD submission or post-G09 browser evidence. The current extended Gate 16 harness was skipped by user instruction; previous Gate 16 evidence remains historical.
- Safety finding: an earlier regression request reached a pre-existing API at `127.0.0.1:8000`; its database is unknown and may have been affected. No cleanup or further request was made. Current runner and full run used only an isolated test DB/API.
- Readiness remains **NOT READY**; no Milestone 10 feature work started.
- Reviewed local closure committed as `4e1d484`; no remote Git operations were performed.

## 2026-11-30 — Final approved pre-Milestone 10 verification update

- Fixed Admin Menu Management to use `canteenService.listCounters`; added a dependency-free service contract regression.
- Updated Order Tracking to search all paginated canteens/counters and list active sessions through the 200-response sessions endpoint. Added seven regression checks. Browser retest found the correct acceptance canteen/session, showed current token #1 and one waiting order, and removed the repeated no-active-session 404 console errors.
- Reconciled all 31 HTTP OpenAPI path templates in `docs/API_CONTRACT.md`; corrected the counter queue route, candidate query parameter, paginated category response, WebSocket ticket route, and staff `/orders` route.
- Full isolated regression passed 48/48 suites, 1,212 checks, 0 failures, exit 0 in 97.0 seconds. Production build passed (100 modules); 516.14 kB minified JavaScript chunk warning remains.
- Gate 16 live two-worker assertions passed using isolated DB `sqms_test_codex_20261130` and persistence-disabled loopback Memurai on port 16437, Redis DB14. The pre-existing Memurai service and its files were not changed.
- Browser verification covered responsive customer checkout/confirmation/tracking/cancel, staff queue/fulfillment, admin overview/management screens, authorization routes, WebSocket connection, and clean console after reload. Gate 11 remains partial for browser expiry and admin CRUD submission.
- Readiness remains **NOT READY**. Menu/order race, live assignment revocation policy, rate-limit policy, and production deployment settings remain open. Milestone 10 has not started.

## 2026-11-30 - Approved pre-Milestone 10 remediation

- Fixed order confirmation unit/line amounts to read `unit_price` and `subtotal`; added five frontend regression assertions and included them in the standard suite.
- Added serialized `is_replayed` response metadata and schema regression checks; reconciled order API paths, fields, statuses and idempotency headers.
- Replaced the Gate 16 false-positive stub with guarded two-worker WebSocket/Pub/Sub checks. It refuses a non-test DB, default Redis port, Redis DB 0, or non-loopback endpoint and does not drop schemas. Live checks remain blocked because no isolated Redis listener was available.
- Final full regression: 46/46 suites, 1,202 checks passed, 0 failed. Production build passed (100 modules); 515.35 kB chunk warning remains.
- Gate 11 post-fix browser verification was not completed because the browser-control host was unavailable. Readiness remains NOT READY; Milestone 10 has not started.

## 2026-11-30 — Pre-Milestone 10 verification closure

- Initialized a local Git repository and established a reviewed baseline checkpoint. No remote was created. Secrets, local environment files, virtual environments, dependencies, generated output, logs, and local DB artifacts are excluded by ignore rules.
- Created isolated PostgreSQL database `sqms_test_codex_20261130`, applied the existing Alembic migrations, and used a separate local API/frontend runtime. The development database `sqms_db` was not modified.
- Full default regression passed: 45/45 suites, 1,196 checks passed, 0 failed, exit 0. First attempt had one CP1252 output-encoding failure; the rerun used process-scoped UTF-8 settings and passed.
- Frontend pagination utility passed 19/19 checks. Production build passed (99 modules) with the known 515.22 kB chunk warning.
- Browser acceptance verified customer login/logout, protected-route redirect, canteen/counter/menu browse, cart addition, order submission and queue token allocation. Found confirmation line unit/subtotal values render as `NaN` while total is ₹25.00. No application source was changed.
- Gate 11 remains PARTIAL. Gate 16 remains BLOCKED because no local Redis service or Docker was available; the optional multi-process suite was not run.
- Updated the project context, roadmap, progress, decisions, gate register, and pre-M10 report with current results and pending requirements.

## Earlier history

The earlier handover/audit is recorded in ROADMAP.md. Reported historical suite totals remain unverified because supporting logs/commands were not recovered.

## 2026-12-01 - Targeted pre-Milestone 10 verification closure

- Corrected Gate 16 harness fixtures so shared-read quotas use a dedicated active customer and Retry-After checks handle case-insensitive response headers. No application source changed.
- Gate 16 current two-worker live verification passed 19 assertions on isolated, persistence-disabled loopback Memurai.
- Final standard regression passed 50/50 suites and 1,233 checks with UTF-8 process output.
- Recorded remaining G06/G11 browser, G15 read-only incident review, G09 concurrency, G18 workload and G19 deployment prerequisites. Milestone 10 remains unstarted.
