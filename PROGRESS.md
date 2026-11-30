# SQMS Progress Record

**Record date:** 2026-11-30 (Asia/Kolkata)

**Authority:** Current evidence-backed checkpoint; earlier records are historical.

## Current checkpoint

- Development remains at Milestone 9, Stage 9.10.7. Only pre-Milestone 10 remediation and verification has been performed; Milestone 10 feature work has not started.
- The order confirmation reads canonical API `unit_price` and `subtotal` fields. The admin menu page now calls the existing paginated `listCounters` service. Order tracking now searches every paginated canteen/counter and uses the paginated active-session endpoint to avoid expected 404 responses.
- `docs/API_CONTRACT.md` now inventories all 31 HTTP OpenAPI paths and reflects the actual queue route, staff candidate query, paginated category response, WebSocket ticket route, and `/staff/orders` route.
- Final verified application changes were committed locally as `c40bb00` (`Close approved pre-Milestone 10 verification`), directly after the prior checkpoint. The browser token-expiry follow-up is recorded in the current report and gate ledger. No Git remote is configured.
- Regression and browser checks used isolated PostgreSQL `sqms_test_codex_20261130`. Development DB `sqms_db` was not accessed or modified.

## Verification completed

- Full `backend/run_all_tests.py`: exit 0; 48/48 suites; 1,212 checks passed; 0 failed; 97.0 seconds. It included 44 backend scripts and four frontend utility/contract suites.
- Focused customer queue lookup regression: 7/7 checks; focused admin menu service contract regression: 3/3 checks.
- Final `npm.cmd run build -- --outDir .build-check` from `frontend/`: exit 0; 100 modules transformed. Output JS is 516.14 kB and Vite retains its >500 kB chunk warning.
- Gate 11 browser acceptance in Brave at 390×844 included customer discovery, menu/cart, order confirmation, tracking, cancellation, mobile layout, staff queue advancement and order preparation/ready transitions, admin overview and management pages, role-protected routes, and live WebSocket status. Post-fix order amounts were ₹25.00 unit, ₹25.00 subtotal, and ₹25.00 total. The latest tracking lookup found the correct canteen and showed serving token #1 with one waiting order. After refresh the browser console had no error badge; the initial repeated 404s no longer occurred.
- Gate 11 token expiry follow-up: authenticated against the isolated test API configured for a one-minute token lifetime, waited past expiry, and reloaded the protected order route. The browser cleared the invalid token and redirected to /login. The API used port 8001 because port 8000 belonged to an unattributed pre-existing server, which was left untouched. No administrator CRUD submission was made.
- Gate 16 live harness ran two Uvicorn worker processes against standalone loopback Memurai `127.0.0.1:16437`, logical DB 14, and the isolated test DB. Cross-worker order events in both directions, audience isolation, no duplicate delivery, scoped recovery after forced Pub/Sub disconnect, REST reconciliation, cross-worker ticket replay rejection, invalid/expired ticket rejection, and deactivated-user ticket rejection all passed. A first attempt shared Redis logical DB 15 with the browser API subscriber and timed out at subscriber isolation; rerunning on DB 14, isolated from the API process, passed all assertions.
- Memurai `CONFIG GET save` was empty and `appendonly` was `no`; its data directory was in a dedicated temp folder. The installed Memurai service remained Stopped/Automatic. Windows Installer 1603/1730 remained tied to the pre-existing product's administrator ownership; no reinstall, service, config, or data changes were made.
- Local runtime returned healthy application and database checks. CORS preflight for `http://127.0.0.1:3000` returned 200 with that origin; `https://unconfigured.invalid` returned 400 with no allow-origin header.
- OpenAPI inventory check found 31/31 HTTP paths named verbatim in the contract. Client-call scan found no missing `canteenService` or `orderService` methods after the admin menu correction. `git diff --check` and harness `py_compile` are recorded with the final commit review.

## Remaining requirements

1. Gate 11 is partial: browser token expiry now clears the session and redirects to login, but administrator CRUD mutations were not submitted in the browser. Backend regression covers the corresponding server paths.
2. G09 policy is approved; implementation gap: checkout does not send a confirmed unit price and the backend does not lock/read menu and category availability against concurrent changes. The approved atomic order/token/snapshot/idempotency guarantees must remain intact.
3. G10 policy is approved; REST authorization already re-reads active assignment rows on each request and event publishing recomputes staff recipients, but assignment updates emit no cross-worker invalidation for already-open WebSockets and a stale-recipient event race is not covered.
4. G18 policy is approved, but no shared rate limiter exists. Token refresh has no route in the current API contract; its limit is dormant until such a route is added.
5. G19 production specification is prepared in docs/PRODUCTION_READINESS.md. Local source controls still need audit/validation, and a real deployment target is intentionally absent; G19 cannot pass until the user approves a target and required live checks. Source defaults have `REDIS_SINGLE_USE_TICKETS=False` and `REDIS_TICKET_FAIL_CLOSED=False`; the browser stores its bearer token in `sessionStorage`.

## Readiness

**NOT READY** for Milestone 10. No verification gate was bypassed. The mandatory remaining policy/runtime and browser criteria are listed above and in `VERIFICATION_GATES.md`; do not start Milestone 10 until they are satisfied and separately approved.
