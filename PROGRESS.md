# SQMS Progress Record

**Record date:** 2026-11-30 (Asia/Kolkata)
**Authority:** Current checkpoint record. Historical claims are not current test results.

## Current checkpoint

- Development checkpoint: Milestone 9, Stage 9.10.7, based on the supplied handover; historical conditional acceptance is not independently proven.
- Task: pre-Milestone 10 verification and closure.
- Application source changes: none. Milestone 10 implementation has not started.
- Git: local repository initialized with an initial checkpoint commit; no remote is configured.
- Test target: isolated PostgreSQL database `sqms_test_codex_20261130`, separate local test API on `127.0.0.1:8000`, and Vite on `127.0.0.1:3000`. Existing development database `sqms_db` was not modified.

## Verification completed

- Alembic migrations applied to the isolated database; current head: `2c9e78f1a45b`.
- `python backend/run_all_tests.py`, run with process-scoped `DEBUG=False`, `PYTHONUTF8=1`, `PYTHONIOENCODING=utf-8`, and the isolated DB URL: exit 0; 45/45 suites passed; 1,196 pass checks, 0 failures; 213.4 seconds. The aggregate includes the frontend utility suite (19 checks). The first run lacked UTF-8 console settings and one suite exited due to CP1252 encoding while printing ₹; the corrected full run passed.
- `node frontend/test_pagination_utils.mjs`: exit 0; 19 passed, 0 failed (also included in the aggregate run).
- From `frontend/`, `npm.cmd run build -- --outDir .build-check`: exit 0; 99 modules transformed. Existing 515.22 kB minified JS chunk warning remains. Temporary build output was removed.
- Browser Gate 11: customer sign-in, protected-route redirect after logout, canteen/counter discovery, menu display, cart addition, order submission, confirmation, queue token allocation, and sign-out were observed using isolated fixtures. The confirmation renders item unit/line amounts as `NaN` although the authoritative total is ₹25.00. Admin/staff screens, responsive layout, session expiry, live WebSocket reconnect/reconciliation and browser console were not checked; Gate 11 remains PARTIAL.
- Redis executable/service and Docker were unavailable; no listener on `127.0.0.1:6379`. Optional live multi-process suite was not run. Gate 16 remains BLOCKED.
- The process environment has an invalid `DEBUG=release` override; commands used process-scoped `DEBUG=False`, with no persistent environment changes.

## Findings and pending work

1. Confirmed browser functional defect: `OrderConfirmation.jsx` reads `unit_price_snapshot` and `subtotal_price_snapshot`, while the API response schema exposes `unit_price` and `subtotal`. Prepare a narrowly scoped remediation stage for user approval; no source changes are authorized in this closure task.
2. Full API contract reconciliation remains open after the auth-path correction.
3. Rate-limit policy/enforcement, production CORS/configuration, WebSocket revocation expectations, and Redis fail-open/single-use policy need decisions and verification.
4. Redis-backed multi-process event/auth/revocation verification needs an isolated Redis service and two API workers.
5. Historical 44-suite/1,144-check and 45-suite/1,196-check reports remain unverified; the new 45-suite run above is independently recorded as current evidence.
6. The test database and acceptance order/fixtures remain on the local machine for this checkpoint; they are not the development DB and are not committed.

## Next eligible stage

Pre-Milestone 10 remediation/closure stage only: propose the confirmation-field correction, then obtain explicit approval before implementing it. After approval, run the applicable regression and browser checks. Do not start Milestone 10 feature work while mandatory gates remain open.
