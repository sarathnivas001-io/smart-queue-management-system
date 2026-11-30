# SQMS Changelog

This records verified workspace changes and checks, not reconstructed commits.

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
