# Verification Gates Register

Statuses: PASS, FAIL, PARTIAL, BLOCKED, NOT VERIFIED, NOT APPLICABLE. PASS requires evidence meeting acceptance criteria. Static inspection is not a runtime, browser, or live-infrastructure pass.

| ID | Gate and acceptance criteria | Evidence from 2026-11-30 | Status | Remaining work |
|---|---|---|---|---|
| G01 | Backend functionality/API workflows | Final isolated standard regression: 46/46 suites, 1,202 checks, 0 failures, exit 0 | PASS | Preserve the verified baseline |
| G02 | Migration/schema/data integrity | Alembic upgrade to head `2c9e78f1a45b`; DB connection suite passed on isolated DB | PASS | None for this baseline |
| G03 | Authentication/RBAC matrix and scope | Full regression, including security matrix and authorization suites, passed on isolated DB | PASS | Production policy remains separate |
| G04 | Customer browse/order/history | Backend workflows pass. Pre-fix browser run covered customer browse/cart/order; amount field mapping is fixed and regression-covered, but post-fix visual retest is unavailable | PARTIAL | Retest confirmation in interactive browser |
| G05 | Staff queue/fulfillment/scope | Automated backend regression passed; staff browser workflow not exercised | PARTIAL | Browser acceptance with staff fixture |
| G06 | Canteen-admin management flows | Automated backend regression passed; admin browser workflow not exercised | PARTIAL | Browser acceptance with admin fixture |
| G07 | Session/token concurrency and closure | Concurrent session/token suites passed in full regression | PASS | None for covered scenarios |
| G08 | Admin mutation concurrency | Dedicated concurrent mutation suite passed in full regression | PASS | None for covered scenarios |
| G09 | Order transactions/idempotency/snapshots | Order integrity/idempotency/workflow suites passed; browser successfully created an order and token. Menu edit/order price-availability race is not settled | PARTIAL | Define race semantics and verify targeted concurrency behavior |
| G10 | WebSocket auth/scope/reliability/revocation | Automated WebSocket/security suites passed; no live cross-process/revocation/reconnect verification | PARTIAL | Complete live Redis multi-worker checks |
| G11 | Actual frontend browser acceptance | Pre-fix customer browse/order journey and route guard were observed. Browser post-fix retest plus staff/admin, responsive, expiry, reconnect/reconciliation and console checks not completed because Brave was minimized and browser host was unavailable | PARTIAL | Restore supported browser control; complete listed scenarios |
| G12 | Pagination and metric accuracy | Frontend utility 19/19 and backend pagination suites passed; no separate live dashboard metric accuracy audit | PARTIAL | Verify displayed metrics against isolated API data |
| G13 | Frontend production build | Final build exit 0; 100 modules transformed; 515.35 kB minified chunk warning | PASS | Record warning; optimization is non-blocking |
| G14 | JavaScript-only compliance | First-party frontend uses JS/JSX; no TypeScript introduced | PASS | Preserve rule on future changes |
| G15 | Fixture safety and cleanup | Full suite used isolated DB; no development DB access. Acceptance fixtures/order remain in dedicated DB | PARTIAL | Verify any future cleanup before disposal; no development data affected |
| G16 | Live Redis multi-process event/auth/revocation | Existing `127.0.0.1:6379` Memurai 8.2.1 uses default persistent configuration and was left untouched. Dedicated non-default loopback `127.0.0.1:16379` did not start. Updated harness safely refuses default port/DB and non-test DB; its live checks were not reached | BLOCKED | Start isolated persistence-disabled Redis on non-default loopback port; run the guarded two-worker suite; verify remaining revocation/reconnect/failure cases |
| G17 | API contract consistency | Relevant order contracts reconciled: request header, status/replay, response item field names and customer routes. Broader endpoint-by-endpoint audit remains | PARTIAL | Complete broader contract-to-route/client audit |
| G18 | Rate limits | No runtime test or approved policy; upstream enforcement unknown | NOT VERIFIED | Define policy and verify app/edge behavior |
| G19 | Production configuration/readiness | No production-like run; localhost CORS and Redis defaults need deployment review | NOT VERIFIED | Review secrets, CORS, TLS, DB, Redis, health/logging/rate limits |
| G20 | Git recovery and secret exclusion | Local repo initialized and baseline checkpoint committed; no remote. Env/secrets, DB, venv, dependencies, generated output/logs ignored; staged inventory reviewed | PASS | Keep local unless user authorizes remote |

The final standard runner contains 46 suites: 44 backend scripts and 2 frontend utility suites. The optional real multi-worker check is guarded separately and is not counted in the default run; the current live attempt remained blocked because its isolated Redis listener was unavailable.
