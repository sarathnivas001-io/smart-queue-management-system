# Verification Gates Register

Statuses: PASS, FAIL, PARTIAL, BLOCKED, NOT VERIFIED, NOT APPLICABLE. PASS requires evidence meeting acceptance criteria. Static inspection is not a runtime, browser, or live-infrastructure pass.

| ID | Gate and acceptance criteria | Evidence from 2026-11-30 | Status | Remaining work |
|---|---|---|---|---|
| G01 | Backend functionality/API workflows | Isolated full regression: 45/45 suites, 1,196 pass checks, 0 failures | PASS | Keep as verified baseline |
| G02 | Migration/schema/data integrity | Alembic upgrade to head `2c9e78f1a45b`; DB connection suite passed on isolated DB | PASS | None for this baseline |
| G03 | Authentication/RBAC matrix and scope | Full regression, including security matrix and authorization suites, passed on isolated DB | PASS | Production policy remains separate |
| G04 | Customer browse/order/history | Backend workflows pass; browser browse/menu/cart/order/confirmation exercised. Confirmation line amounts show `NaN` | PARTIAL | Fix under approved stage; rerun UI and regression |
| G05 | Staff queue/fulfillment/scope | Automated backend regression passed; staff browser workflow not exercised | PARTIAL | Browser acceptance with staff fixture |
| G06 | Canteen-admin management flows | Automated backend regression passed; admin browser workflow not exercised | PARTIAL | Browser acceptance with admin fixture |
| G07 | Session/token concurrency and closure | Concurrent session/token suites passed in full regression | PASS | None for covered scenarios |
| G08 | Admin mutation concurrency | Dedicated concurrent mutation suite passed in full regression | PASS | None for covered scenarios |
| G09 | Order transactions/idempotency/snapshots | Order integrity/idempotency/workflow suites passed; browser successfully created an order and token. Menu edit/order price-availability race is not settled | PARTIAL | Define race semantics and verify targeted concurrency behavior |
| G10 | WebSocket auth/scope/reliability/revocation | Automated WebSocket/security suites passed; no live cross-process/revocation/reconnect verification | PARTIAL | Complete live Redis multi-worker checks |
| G11 | Actual frontend browser acceptance | Isolated browser verified customer sign-in/out, protected redirect, browse/menu/cart/order/token; order line prices show `NaN`. Admin/staff, responsive, expiry, reconnect/reconciliation, console not checked | PARTIAL | Fix confirmation rendering and complete remaining browser scenarios |
| G12 | Pagination and metric accuracy | Frontend utility 19/19 and backend pagination suites passed; no separate live dashboard metric accuracy audit | PARTIAL | Verify displayed metrics against isolated API data |
| G13 | Frontend production build | Build exit 0; 99 modules transformed | PASS | Record 515.22 kB chunk warning; optimization is non-blocking |
| G14 | JavaScript-only compliance | First-party frontend uses JS/JSX; no TypeScript introduced | PASS | Preserve rule on future changes |
| G15 | Fixture safety and cleanup | Full suite used isolated DB; no development DB access. Acceptance fixtures/order remain in dedicated DB | PARTIAL | Verify any future cleanup before disposal; no development data affected |
| G16 | Live Redis multi-process event/auth/revocation | Redis and Docker unavailable; `127.0.0.1:6379` has no listener; optional suite not run | BLOCKED | Provide isolated Redis and two backend workers |
| G17 | API contract consistency | Auth path corrected; full route/request/response comparison remains incomplete | PARTIAL | Reconcile all documented endpoints and callers |
| G18 | Rate limits | No runtime test or approved policy; upstream enforcement unknown | NOT VERIFIED | Define policy and verify app/edge behavior |
| G19 | Production configuration/readiness | No production-like run; localhost CORS and Redis defaults need deployment review | NOT VERIFIED | Review secrets, CORS, TLS, DB, Redis, health/logging/rate limits |
| G20 | Git recovery and secret exclusion | Local repo initialized and baseline checkpoint committed; no remote. Env/secrets, DB, venv, dependencies, generated output/logs ignored; staged inventory reviewed | PASS | Keep local unless user authorizes remote |

The default runner contains 45 standard suites. The optional Redis/multi-worker suite was intentionally not run because its required live service was unavailable. The historical 44/1,144 and 45/1,196 claims remain unverified; the current full run is documented separately in PROGRESS.md.
