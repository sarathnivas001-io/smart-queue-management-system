# SQMS Progress Record

**Record date:** 2026-11-30 (Asia/Kolkata)
**Authority:** Current checkpoint record. Historical claims remain separately labeled.

## Current checkpoint

- Development checkpoint: Milestone 9, Stage 9.10.7; approved work is the pre-Milestone 10 remediation/verification stage only.
- Order confirmation now reads canonical `OrderItemResponse.unit_price` and `.subtotal` fields with safe display fallbacks. A frontend regression suite is included in the consolidated runner.
- API response schema now preserves `is_replayed`; relevant order routes, request headers, statuses, response fields and customer route paths were reconciled in `docs/API_CONTRACT.md`.
- Milestone 10 feature work has not started.
- Git contains the local baseline commits `b2026b8` and `e2dcb8d`; current remediation changes are pending local commit. No remote is configured.
- PostgreSQL test target: isolated `sqms_test_codex_20261130`. Development database `sqms_db` was not modified.

## Verification completed

- Final `backend/venv/Scripts/python.exe backend/run_all_tests.py` run with process-scoped `DEBUG=False`, UTF-8 console settings and isolated `DATABASE_URL`: exit 0; 46/46 suites, 1,202 checks passed, 0 failed; 150.0 seconds. The total includes five order amount regression checks.
- The final order schema suite passed 13 checks; the new `node frontend/test_order_item_amounts.mjs` passed 5 checks.
- Final `npm.cmd run build -- --outDir .build-check` from `frontend/`: exit 0; 100 modules transformed. Vite reports a 515.35 kB minified JS chunk (>500 kB).
- `python -m py_compile backend/test_stage8_multi_worker_processes.py` and `git diff --check` passed.
- Customer browser flow had been observed before this fix. The post-fix browser retest and remaining Gate 11 staff/admin/responsive/session/console scenarios were not completed: the Brave window was minimized and the CUA browser host unavailable. Gate 11 remains PARTIAL.
- Memurai 8.2.1 is present. A loopback listener on `127.0.0.1:6379` was found using the default `C:\Program Files\Memurai\memurai.conf`, with RDB snapshot settings enabled. It was left untouched. A test-only Memurai listener on `127.0.0.1:16379` did not start. Gate 16 remains BLOCKED.
- The MSI installation attempt returned Windows Installer 1603/1730 while attempting to reconfigure/remove an existing Memurai product that required administrator ownership. No service or firewall option was enabled by our commands. The already-present Redis-compatible process and its data/config were not changed.
- The optional multi-worker script was found to be a placeholder that emitted PASS without assertions. It was replaced with a loopback-only, `sqms_test_*`-guarded integration harness for two real workers, recipient isolation and cross-worker ticket replay; it exits blocked when its dedicated Redis listener is absent. The live assertions did not run because port 16379 was unavailable.
- A preliminary regression attempt was invalid because the API required by Stage 9 suites had been stopped; after restoring it against the isolated DB, the final full run passed. An initial build attempt also hit a sandbox access denial; the authorized workspace-access build passed.

## Remaining blockers and requirements

1. Gate 11 needs an interactive post-fix browser confirmation and the remaining staff/admin, responsive, session-expiry, console and realtime scenarios. The browser-control host must be restored or a supported browser session provided.
2. Gate 16 needs an isolated non-default loopback Redis-compatible listener and the updated two-worker harness run to completion. Do not repoint tests to the existing persistent `127.0.0.1:6379` process.
3. Gate 16 does not yet establish account/assignment revocation semantics, reconnect reconciliation, or Redis failure recovery across live processes.
4. Gate 17 is improved for relevant customer/staff order contracts but a complete endpoint-by-endpoint API audit remains open.
5. G09 menu price/availability race semantics, G12 live metric accuracy, G18 rate-limit policy/enforcement, and G19 production configuration remain unresolved or unverified.

## Readiness

**NOT READY** for Milestone 10. Regression/build pass, but mandatory interactive browser and live Redis prerequisites plus policy/runtime checks remain open. No verification gate was bypassed or inferred from a mock. Continue only the approved pre-M10 closure scope until these prerequisites are satisfied; obtain separate approval before any Milestone 10 stage.
