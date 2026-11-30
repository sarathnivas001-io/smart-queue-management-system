# SQMS Changelog

This records verified workspace changes and checks, not reconstructed commits.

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
