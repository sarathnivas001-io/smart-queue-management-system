# SQMS Progress Record

**Record date:** 2026-12-01 (Asia/Kolkata)

**Authority:** Current pre-Milestone 10 checkpoint; see `VERIFICATION_GATES.md` and `PRE_MILESTONE_10_REPORT.md` for evidence and limitations.

## Current checkpoint

- Development remains at Milestone 9, Stage 9.10.7. Pre-M10 policy remediation is implemented locally; Milestone 10 feature work has not started.
- Current local commit is `4e1d484` (`Close approved pre-Milestone 10 remediation`), after base `1847c07`. No remote operation was performed.
- G09 checkout now sends customer-confirmed unit prices, rejects changed prices or unavailable items with structured 409 responses, locks menu/category rows in deterministic ID order, and preserves one-transaction token/order/item snapshot creation and idempotent replay.
- G10 assignment changes publish post-commit invalidation; local/cross-worker handlers close user sockets; staff event delivery and reconnect check database assignment scope.
- G18 adds shared Redis sliding-window limits and the approved defaults, 429/Retry-After, fail-closed HTTP 503, trusted-proxy identity handling, hashed Redis key components, WebSocket refusal, and allowance for same-key order retries. Token refresh remains dormant because no route exists.
- API contract and regression safety checks now reflect the current implementation. The standard runner contains 50 suites (45 backend and 5 frontend); all API suites require an explicit credential-free loopback URL on a non-default port and test-named database.
- `AGENTS.md` now requires task-scoped inspection, reuse of unchanged verified context, targeted tests per change, full suites only at closure/significant integration/explicit request, relevant browser/live Redis verification, bounded commands, and concise milestone documentation. Security and acceptance criteria remain mandatory.

## Verification completed in this closure

- `python backend/run_all_tests.py`: exit 1; **47/50 suites**; **1,207 passed checks, 12 failed checks**; 106.1 seconds. The three failing suites are `test_stage9_9_gap_closure.py` (5 live Pub/Sub event assertions), `test_stage9_10_staff_permission_lifecycle.py` (4 live WebSocket event assertions), and `test_stage9_10_websocket_security.py` (3 live event/isolation assertions). Their REST checks pass. Redis was unavailable and the user explicitly chose to skip live Redis verification; failures remain visible.
- Deterministic `backend/test_stage10_rate_limit_policy.py`: 7/7 checks passed using fake Redis, including exact thresholds, atomic concurrent buckets, idempotent retry quota behavior, proxy trust, fail-closed outage response, and unsafe production config rejection.
- Frontend regressions in the full run: pagination 19/19, order amount 5/5, admin menu contract 3/3, tracking lookup 7/7, order-price confirmation 4/4.
- Production build `npm.cmd run build -- --outDir .build-pre-m10-closure`: exit 0; 100 modules transformed; 516.95 kB minified JS chunk warning. The sandboxed first attempt was denied access to Vite/esbuild files; the user approved the elevated retry, which succeeded.
- Browser availability check: browser access host unavailable; Brave showed only New Tab. No authenticated test session or CRUD submission was available. Earlier Nov 30 browser evidence remains historical and does not verify the G09 changes.
- The current Gate 16 live harness was not run after adding G10/G18 assertions because the user chose “Skip live Redis verification.” The earlier successful 2-worker Gate 16 result remains historical, predating these assertions.
- The current run's owned test API on `127.0.0.1:18101` was stopped after verification. Existing Memurai service/data were not modified.

## Data-safety finding

An earlier attempt before the runner guard was added sent regression HTTP requests to a pre-existing API on `127.0.0.1:8000`. That service's database target was not established; those requests may have changed application data. No cleanup, reset, or further request was made against that service. This means we cannot assert that the development database was untouched across the entire work period. G15 is partial pending operator review of the pre-existing API/database. The later current full run used only `sqms_test_codex_20261130` and port 18101.

## Remaining mandatory prerequisites

1. Live isolated Redis verification of Gate 16, G10 cross-worker revocation/race semantics, and G18 shared quotas/outage handling.
2. Full regression rerun with working isolated Redis and resolution of any residual failures.
3. Browser sign-in/access restored for actual customer/staff workflows and administrator CRUD submissions, including post-G09 price conflict and reconfirmation.
4. Operator review of the pre-existing port-8000 service/database due to the isolated-runner incident above.
5. Peak-hour traffic/load review of the initial G18 limits; no observed production traffic or capacity data is available.
6. G19 production target approval and target-specific TLS, backup/restore, capacity, and live security verification. No external or public deployment is authorized.

## Readiness

**NOT READY** for Milestone 10. The policy source changes are present and substantial deterministic coverage passes, but live Redis, browser acceptance, a clean complete regression, and data-isolation review remain open. No Milestone 10 implementation has started. No remote Git operations were performed.
