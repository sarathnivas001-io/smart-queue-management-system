# SQMS Progress Record

**Record date:** 2026-12-01 (Asia/Kolkata)

**Authority:** Current pre-Milestone 10 checkpoint; see `VERIFICATION_GATES.md` and `PRE_MILESTONE_10_REPORT.md` for evidence and limitations.

## Current checkpoint

- Development remains at Milestone 9, Stage 9.10.7. Pre-M10 policy remediation is implemented locally; Milestone 10 feature work has not started.
- Starting checkpoint for this continuation was `c6529ad` (`Complete targeted pre-M10 verification closure`). No remote operation was performed.
- G09 checkout now sends customer-confirmed unit prices, rejects changed prices or unavailable items with structured 409 responses, locks menu/category rows in deterministic ID order, and preserves one-transaction token/order/item snapshot creation and idempotent replay.
- G10 assignment changes publish post-commit invalidation; local/cross-worker handlers close user sockets; staff event delivery and reconnect check database assignment scope.
- G18 adds shared Redis sliding-window limits and the approved defaults, 429/Retry-After, fail-closed HTTP 503, trusted-proxy identity handling, hashed Redis key components, WebSocket refusal, and allowance for same-key order retries. Token refresh remains dormant because no route exists.
- API contract and regression safety checks now reflect the current implementation. The standard runner contains 50 suites (45 backend and 5 frontend); all API suites require an explicit credential-free loopback URL on a non-default port and test-named database.
- `AGENTS.md` now requires task-scoped inspection, reuse of unchanged verified context, targeted tests per change, full suites only at closure/significant integration/explicit request, relevant browser/live Redis verification, bounded commands, and concise milestone documentation. Security and acceptance criteria remain mandatory.

## Verification completed in this continuation

- Preserved prior full regression evidence at `c6529ad`: 50/50 suites, 1,233 checks, zero failures. No full suite or production build was repeated because this continuation made focused backend concurrency/security changes only.
- G09 targeted `backend/test_stage7_order_creation.py`: exit 0, 23 pass markers and zero failures against `sqms_test_codex_20261130`. Added checkout-first and update-first item-availability/category-deactivation cases; committed changes are rejected without order/token allocation, while a checkout that owns the catalog lock commits at the validated available state.
- G18 deterministic `backend/test_stage10_rate_limit_policy.py`: exit 0, 8/8, including the WebSocket 1013 outage branch before ticket-store access.
- G18 live outage: isolated, persistence-disabled Redis was stopped while isolated API was running. Login reached 401 while Redis was healthy; after outage, three login attempts returned 503/Retry-After 5. Authenticated reads, order creation and admin mutations also returned 503/Retry-After 5. A valid-ticket WebSocket outage reached the fail-closed 1013 path; the live client observed HTTP 403 because the socket was rejected before acceptance.
- Targeted `backend/test_stage9_10_websocket_security.py`: exit 0, 16/16 with live isolated Redis/API and WebSocket limit override 100; existing `InvalidStatusCode` deprecation warning only.
- G10 retains the successful prior 19-assertion Gate 16 evidence; it was not repeated. It verifies cross-worker revocation, REST denial, reconnect authorization, recipient isolation and unrelated assignment retention.
- The expanded outage probe briefly failed cleanup because an async engine was reused across event loops. Read-only review found exactly two synthetic G18 users with zero orders; only those new test users were deleted and removal verified. No existing user or order record was changed. An optional TestClient attempt required missing `httpx2`; no dependency was installed, and the Uvicorn live path supplied the evidence.
- The computer-use native pipe was unavailable on two attempts (including after session reset). No browser workflow was submitted. The previous production build remains applicable; frontend inputs did not change.
- Task-owned Redis/API listeners were stopped. G15 remains partial and G19 remains blocked/deferred.

## Data-safety finding

Before the runner guard was added, an earlier regression attempt sent HTTP test requests to a pre-existing API at `127.0.0.1:8000`. Read-only recovery identified 22 historical test scripts with that hard-coded API base, covering user, canteen, counter, staff, category, menu, session and order workflows. The evidence does not establish which scripts/requests completed, the request bodies or fixture IDs, or the service database. Port 8000 has no listener now and process/history metadata could not be read. No further requests, cleanup, reset or data change was made. G15 remains partial; the operator must identify the service/database and review likely fixtures read-only. Do not assume the development DB was untouched.

## Remaining prerequisites

### Milestone 10 development readiness

1. G04/G06/G11: restore the browser-control host and provide an authenticated isolated QA session. Submit customer checkout/price conflict reconfirmation, staff queue/fulfillment, protected-route checks, and administrator create/read/update/soft-deactivate plus validation/authorization/resource-isolation scenarios.
2. G15: follow the read-only incident investigation procedure in `DECISIONS.md`; identify the former port-8000 service and database, correlate logs with the 22 affected test suites, and determine which records are confirmed affected/unaffected/unknown. Do not modify or delete existing records.

### Production release readiness

1. G18: review the approved configurable rate limits against measured peak-hour traffic/capacity; no traffic estimates are available. Required inputs include user/request/order bursts, NAT sharing, retries/reconnects, admin bulk activity, workers and Redis throughput/latency.
2. G19: remains formally deferred and BLOCKED until a production target is approved and target-specific TLS, secrets/configuration, CORS/security, health/logging, database backup/restore, capacity and live security checks pass. Do not repeat the provider-independent preparation.

## Readiness

**Milestone 10 development readiness: NOT READY** pending G04/G06/G11 browser acceptance and G15 incident disposition. G09, G10 and G18 development behavior is verified. **Production release readiness: BLOCKED** because G19 is deferred and workload-based G18 capacity validation is pending. No Milestone 10 implementation has started. No remote Git operations were performed.
