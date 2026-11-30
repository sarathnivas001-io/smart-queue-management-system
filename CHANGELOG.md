# SQMS Changelog

This records verified workspace changes and checks, not reconstructed commits.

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
