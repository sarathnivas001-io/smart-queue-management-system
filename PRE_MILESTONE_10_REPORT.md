# Final Pre-Milestone 10 Remediation and Readiness Report

**Assessment date:** 2026-11-30 (Asia/Kolkata)
**Readiness:** **NOT READY** — mandatory prerequisites remain incomplete.
**Scope:** approved order confirmation fix, order contract reconciliation, regression coverage, Gate 11/Gate 16 verification and project-record updates. Milestone 10 feature work has not started.

## Completed remediation

- `OrderConfirmation.jsx` now formats the backend's canonical `unit_price` and `subtotal` decimal-string fields via a small utility; invalid/missing values use a safe `-` fallback instead of `NaN`.
- Added frontend regression coverage and included it in the standard runner.
- Added `OrderResponse.is_replayed` to the public schema so idempotency metadata survives response-model serialization; expanded order-schema regression coverage.
- Reconciled relevant order endpoints, idempotency header/statuses, order/item response fields and customer routes in `docs/API_CONTRACT.md`.
- Replaced the Gate 16 multi-worker placeholder (which printed PASS without testing) with guarded, network-level checks for two Uvicorn processes, isolated Redis Pub/Sub fanout, recipient scoping and single-use ticket replay. It refuses non-test databases, non-loopback Redis, default port 6379 and Redis DB 0; no schema is dropped.

## Verification evidence

| Check | Result |
|---|---|
| Full standard regression, isolated PostgreSQL | Exit 0; 46/46 suites; 1,202 passed checks; 0 failed; 150.0 sec |
| Order item amount utility | 5/5 assertions, included in the aggregate |
| Order response schema | 13 checks passed, included in the aggregate |
| Production frontend build | Exit 0; 100 modules; 515.35 kB minified JS chunk warning remains |
| Multi-worker script syntax | `py_compile` exit 0 |
| Gate 16 live run | Blocked: dedicated `127.0.0.1:16379` listener unavailable; no live assertions claimed |
| Gate 11 post-fix browser retest | Not completed: native browser was minimized and CUA browser host unavailable |

The final regression used process-scoped `DEBUG=False`, UTF-8 console settings and `sqms_test_codex_20261130`. The development DB `sqms_db` was not modified. Stage 9 tests requiring HTTP ran with a separate API pointed only at the isolated test DB. A first attempt without the API was stopped and not counted as evidence. One first-pass Redis broadcast assertion was transient; the final complete run passed it.

## Redis environment investigation

Memurai 8.2.1 was available on the host. The official MSI attempts returned Windows Installer 1603/1730 because Windows attempted to reconfigure/remove an existing Memurai product requiring administrator ownership. A running process was found on `127.0.0.1:6379` using `C:\Program Files\Memurai\memurai.conf` and the default RDB snapshot policy. That listener was not changed or used because it is not isolated. No test-only listener on `127.0.0.1:16379` could be started. The optional harness was run against that dedicated target and correctly reported `[BLOCKED]`, exit 2. No Windows service or firewall rule was configured by our installation command.

## Gate summary

- **PASS:** G01, G02, G03, G07, G08, G13, G14, G20.
- **PARTIAL:** G04, G05, G06, G09, G10, G11, G12, G15, G17.
- **BLOCKED:** G16.
- **NOT VERIFIED:** G18, G19.

See `VERIFICATION_GATES.md` for evidence and remaining criteria.

## Mandatory remaining work

1. Restore supported interactive browser access and retest the fixed customer order confirmation; complete remaining staff/admin/responsive/session/console checks.
2. Provide a dedicated loopback Redis-compatible process on a non-default port with persistence disabled; run the updated two-worker checks. Do not use the existing persistent listener.
3. Verify live reconnect/reconciliation, failure recovery and user/assignment revocation behavior before closing G16/G10.
4. Complete the broader API endpoint audit and settle menu-price race, rate-limit and production CORS/Redis policies.

**Conclusion:** Milestone 10 is not eligible to start. No gate was waived, no development data was changed, and no remote Git operation was performed. The approved remediation is ready for local review/commit, but readiness remains NOT READY until the mandatory gates above are satisfied.
