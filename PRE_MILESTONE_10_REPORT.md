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
- **NOT VERIFIED:** G18.
- **BLOCKED:** G19 (no approved deployment target; local hardening checks remain pending).
- **Local execution blockers:** none identified; G19 remains externally blocked pending target approval.

Gate 11 remains partial because an administrator CRUD mutation was not submitted in the browser. Browser token expiry and cleanup are now verified. G09, G10, and G18 policies are approved but implementation/verification remains open. G19 has a provider-independent spec but no approved target.


## Approved policy audit and remediation plan (implementation not yet begun)

G09, G10, G18 and the provider-independent G19 architecture were explicitly approved on 2026-11-30 and are recorded in `DECISIONS.md`. The architecture remains React/Vite + FastAPI + PostgreSQL + Redis. The existing verified 48-suite/1,212-check baseline and Gate 16 live result remain historical evidence; they do not cover the newly approved policies.

### G09 findings and planned stage P10-A

- `OrderItemCreate` currently contains item ID, quantity and notes only. It does not carry the customer-confirmed unit price, so a menu edit between frontend preflight and API order creation can change the payable amount without the API detecting that the customer must reconfirm.
- `Cart.jsx` does a useful preflight and stops when it observes a price change, but request payloads contain no price confirmation. The backend trusts only current menu prices (correctly) yet does not compare them with the displayed price. `MenuItemUnavailableError` is currently mapped to 404, not the approved 409 response with refreshed item information.
- Checkout currently reads menu/category rows without explicit row locks, then allocates a token and writes the order/items in one transaction. The atomic pattern, server-side Decimal pricing, snapshots, idempotency replay and rollback on errors are existing invariants to preserve.
- Proposed scope: add a required confirmed-unit-price value per order line; include it in request fingerprint semantics; lock requested menu and category rows in deterministic ID order; validate all availability/price/scope before token allocation; return structured 409 conflict information with the current item name/price/availability; update the cart only to display the new proposal and require another customer action with a fresh key after a definitive conflict. Preserve the existing idempotency key on ambiguous network outcomes. No schema migration is expected.
- Acceptance: stale price and unavailable-item conflicts create no order/items and consume no queue token; changed price data is sufficient for reconfirmation; no partial orders; all permutations of concurrent menu price/availability/category edits and checkout have deterministic PostgreSQL transaction outcomes; equal-key retry still replays once; conflicting key/payload still conflicts; snapshots remain immutable and failures fully roll back.

### G10 findings and planned stage P10-B

- REST `get_current_user` reads active user state from PostgreSQL per request and `require_canteen_staff` queries active assignments per request. Event publishing recomputes active staff recipient IDs from PostgreSQL. These are existing protections, not new live race evidence.
- Staff assignment changes commit in `update_staff_assignment` but do not publish a cross-worker authorization invalidation. The WebSocket manager stores connections by user only; it does not track or explicitly invalidate assignment scope, and the WebSocket handshake checks active user state but not current staff assignments. Existing event recipient selection limits normal dispatch, but no deterministic test covers a recipient list computed before a revocation and delivered after its commit.
- Proposed scope: implement post-commit cross-worker assignment invalidation for existing sockets, preserve assignments not changed by the requested mutation, verify reconnect reads current user/assignment state, and close the stale-recipient event race so post-commit protected events cannot be delivered. No historical records or assignment rows beyond the authorized mutation are changed.
- Acceptance: REST requests after revocation return 403; events after revocation are not delivered on either worker; sockets are invalidated across workers and reconnect sees current assignments; unrelated counter/canteen assignments continue to authorize their own events; controlled barriers exercise both sides of the commit boundary; staff history and customer/order delivery remain intact.

### G18 findings and planned stage P10-C

- There is no app rate limiter or `Retry-After` handling. `RedisManager.client` already exists and Redis is used by Pub/Sub and ticket replay protection. `redis.asyncio` is imported by source and the optional Gate 16 harness, but `backend/requirements.txt` has no `redis` declaration; the local venv reports redis-py 8.2.0, so Stage P10-C should declare that existing runtime dependency without installing/upgrading it.
- No token refresh endpoint exists in `docs/API_CONTRACT.md`; the approved refresh limit cannot be exercised until such a route is part of a separately approved API change.
- Proposed scope: a configurable, shared Redis atomic limiter using the approved per-minute policies, structured HTTP 429 plus `Retry-After`, fail-closed HTTP 503 when shared enforcement is unavailable, secure account/user/IP key derivation, explicit trusted proxy allowlisting, and a non-HTTP rejection for over-limit WebSocket handshakes. Declare the already-used Redis dependency at the version verified in the locked local environment (or request a separate dependency decision if unavailable). Cover all applicable auth/order/read/admin/WS routes; idempotent orders count as requests but retries retain the same idempotency behavior.
- Acceptance: deterministic boundary and concurrency tests; exact per-route limits; shared worker counts; spoofed forwarded headers ignored from untrusted peers and parsed only from configured proxy peers; 429/Retry-After values; Redis unavailable/timeout fails closed; existing ticket policy and Pub/Sub remain intact. Review load implications at expected peak-hour rates before claiming capacity suitability. The refresh limit stays documented as dormant/not applicable.

### G06/G11 browser scope

After approved implementation stages, use only isolated acceptance data. Exercise submitted admin create/read/update and soft-deactivate workflows (the current API has no hard-delete endpoints; hard deletion would conflict with history-preservation rules), validation errors, role denial, cross-canteen/counter isolation, plus the applicable customer/staff ordering and queue workflows. Capture actual submitted outcomes; page navigation alone does not pass CRUD. The previous post-fix confirmation amount evidence is retained, and the corrected checkout must be reconfirmed after G09 changes.

### G19 specification and local/target boundary

- `docs/PRODUCTION_READINESS.md` now specifies provider-independent frontend/API/database/Redis topology, secret/configuration policy, HTTPS/CORS/host/proxy/security-header requirements, health/observability, backup/recovery, and release operations.
- Current code has localhost-only hardcoded CORS, `DEBUG=True` default, no production proxy allowlist, no explicit trusted-host or security-header middleware, and separate process-only/database health endpoints. Source defaults leave Redis ticket single-use/fail-closed false. No production provider/target or backup/recovery procedure is recorded in the repository.
- Proposed local verification checks startup configuration validation, CORS/host/proxy behavior, security headers, health/readiness behavior, logging redaction, and Redis outage handling against isolated services. No public deployment, external infrastructure change, or production credential is authorized. G19 must remain NOT VERIFIED/BLOCKED pending an approved target and live evidence.

### Stage approvals required

`AGENTS.md` requires explicit approval before each implementation stage. The immediate approval request is only for P10-A (G09). P10-B, P10-C and any G19 source-hardening stage will be proposed separately after the preceding stage is complete and regression-tested. Documentation/specification work does not authorize source implementation.

## Remaining mandatory prerequisites

1. Complete the separately approved implementation and verification stages P10-A, P10-B and P10-C.
2. Complete isolated browser submission scenarios for G06/G11 after source stages.
3. Perform and record local G19 configuration/security checks; production deployment target and actual live validation remain user-controlled external prerequisites.
4. Re-run the full isolated regression, Gate 16 harness, and production build after all implementation changes, then reconcile the final gate statuses.

**Conclusion:** SQMS is not eligible to begin Milestone 10. The approved local fixes and verification are recorded; remaining policy, production, and browser criteria require closure. No development data, existing Memurai service, or persistent Memurai data was changed; no remote Git operation was performed.
