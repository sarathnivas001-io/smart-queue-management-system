# Pre-Milestone 10 Verification and Readiness Report

**Assessment date:** 2026-11-30 (Asia/Kolkata)
**Readiness:** **NOT READY**

**Scope:** approved pre-Milestone 10 remediation, browser acceptance, Redis live verification, contract reconciliation, and record updates. Milestone 10 feature work has not started.

**Local verification commit:** `c40bb00` (`Close approved pre-Milestone 10 verification`); no remote operation was performed.

## Approved corrections

- Order confirmation amount formatting now maps the backend `OrderItemResponse.unit_price` and `subtotal` fields, with safe fallbacks. Its regression suite remains in the standard runner.
- `OrderResponse.is_replayed` is serialized and covered by the order schema regression suite; order request/replay and response contracts are documented.
- Admin menu management now calls the existing `canteenService.listCounters` method. The added dependency-free regression guard checks caller and service pagination contracts.
- Customer order tracking now paginates through canteens and counters and uses `GET .../sessions?status=ACTIVE&page=1&size=1`. An empty active-session page is a successful response, so idle counters no longer generate expected 404 console errors. Bounded batches stop searching once the matching session is found. Seven regression checks cover the query, authentication, pagination, and component use.
- `docs/API_CONTRACT.md` records all 31 HTTP OpenAPI path templates and corrects the counter queue path, staff candidate query, category pagination, WebSocket ticket path, and staff route hierarchy.

## Final verification evidence

| Check | Result |
|---|---|
| Complete isolated regression | `backend/run_all_tests.py`: exit 0; 48/48 suites; 1,212 checks passed; 0 failures; 97.0 seconds |
| Customer queue lookup regression | 7/7 checks passed |
| Admin menu service contract regression | 3/3 checks passed |
| Production build | `npm.cmd run build -- --outDir .build-check`: exit 0; 100 modules; 516.14 kB minified JS chunk warning (>500 kB) |
| Gate 11 browser | 390×844 Brave acceptance covered customer browse/cart/order/amounts/tracking/cancel, staff token/fulfillment operations, admin overview and management screens, protected routes, responsive layout, live connection, and console. The fixed menu page displayed the acceptance item. Current order confirmation showed unit ₹25.00, subtotal ₹25.00, total ₹25.00. Customer tracking found canteen/counter context and displayed serving token #1 and one waiting order. No console error badge remained after reload. |
| Gate 11 token expiry | Authenticated the acceptance customer against the isolated API with a process-local one-minute token lifetime; after expiry, reloading the protected order route cleared the token and redirected to `/login`. The pre-existing server on port 8000 was left untouched; test API used port 8001 and `sqms_test_codex_20261130`. |
| Gate 16 two-worker test | Exit 0 against isolated DB `sqms_test_codex_20261130`, standalone Memurai loopback port 16437, logical DB 14. Both worker directions, customer/staff audience isolation, duplicate prevention, Pub/Sub reconnect/recovery, REST reconciliation, single-use ticket replay, invalid/expired tickets, and inactive-user revocation passed. |
| Gate 12 queue metric cross-check | After test orders were canceled, isolated DB formula and live counter queue API both reported session 75 serving token 1 and waiting count 0. Earlier live browser state with one pending order displayed one waiting order and serving token 1. |
| API route inventory | `app.openapi()` has 31 HTTP path templates; 31/31 are represented in the contract. Client-use scan found no missing `canteenService` or `orderService` method exports. |
| Local runtime/CORS | `/health` and `/health/db` were healthy. Allowed localhost preflight returned 200 with the expected origin; an unconfigured HTTPS origin returned 400 with no allow-origin header. This is local runtime evidence, not production certification. |
| Data/service safety | All automated and browser tests used `sqms_test_codex_20261130`; development DB `sqms_db` was not modified. Installed Memurai service stayed Stopped/Automatic. No system configuration, service registration, or persistent data was changed. |

The first live Gate 16 attempt used logical Redis DB 15, which the browser API also subscribed to; subscriber isolation timed out before live event assertions. The harness was rerun on logical DB 14, isolated from that API subscriber, and every required live assertion passed. This initial failure is retained as an environment isolation finding, not a waived test.

The existing Memurai MSI state was investigated without rerunning installation: Windows Installer returned 1603/1730 because the existing product's reconfiguration/removal requires administrator ownership. The standalone verification server was configured on loopback with empty `save`, `appendonly no`, and a temp-only data directory. The existing Memurai service and its configuration/data were left untouched.

## Gate assessment

- **PASS:** G01, G02, G03, G04, G05, G07, G08, G12, G13, G14, G15, G16, G17, G20.
- **PARTIAL:** G06, G09, G10, G11.
- **NOT VERIFIED:** G18, G19.
- **BLOCKED:** none for the approved local verification work.

Gate 11 remains partial because an administrator CRUD mutation was not submitted in the browser. Browser token expiry and cleanup are now verified. Gate 09 needs approved price/availability race semantics. Gate 10 needs approved live assignment revocation expectations. Gate 18 needs an approved rate-limit policy. Gate 19 needs a production deployment target and approved CORS/Redis/security settings.

## Remaining mandatory prerequisites

1. Approve menu-price/availability race semantics and verify the order mutation behavior.
2. Define the expected live WebSocket behavior/window after staff assignment revocation and verify it across workers.
3. Complete a browser administrator mutation check if required by the Gate 11 acceptance profile.
4. Define rate limits and the approved layer (application or gateway), then verify enforcement.
5. Provide production deployment configuration/target and confirm CORS origins, TLS, PostgreSQL/Redis connectivity, single-use ticket enforcement, and fail-closed policy.

**Conclusion:** SQMS is not eligible to begin Milestone 10. The approved local fixes and verification are recorded; remaining policy, production, and browser criteria require closure. No development data, existing Memurai service, or persistent Memurai data was changed; no remote Git operation was performed.
