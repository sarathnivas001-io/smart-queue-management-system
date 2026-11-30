# SQMS Architectural Decisions and Constraints

This register distinguishes existing constraints, approved policies, and open proposals.

## Confirmed constraints

| Decision | Basis |
|---|---|
| Preserve existing modular monolith | React/Vite frontend and FastAPI/Python backend in source; user says continue without rebuilding. |
| Frontend JavaScript/JSX only; no TypeScript | User instruction and current .js/.jsx source. |
| Preserve Python backend | Existing code, dependencies and migrations. |
| PostgreSQL is authoritative | Async SQLAlchemy, PostgreSQL migrations/constraints, service persistence. |
| Validate price/availability server-side | Order service reads menu data and calculates Decimal totals. |
| Token allocation stays in caller transaction | queue_service.allocate_next_token uses atomic update and does not commit. |
| Order/item snapshots persist transactionally | Order service commits order and order items after allocation; item name/price/subtotal snapshots are stored. |
| Keep idempotency/fingerprint behavior | Order model/service and unique key constraint. |
| No independent token allocation commit | Explicit service contract; preserve. |
| Enforce backend RBAC/resource scope | core/deps.py and routers/services; frontend guards are not security. |
| Preserve historical order/session integrity | Restrictive FKs, item snapshots, lifecycle rules and safe closure. |
| Reuse Redis/WebSocket design | Existing Redis fanout, ticket, connection manager and reconnecting client. |
| Redis Pub/Sub is not durable event storage | PostgreSQL remains source of truth; REST reconciliation follows reconnect. |
| Avoid unnecessary dependencies/architecture changes | User restriction and existing stack. |
| Verification uses disposable PostgreSQL and isolated local services | The 2026-11-30 authorized test setup; development DB `sqms_db` was not modified. |

## Existing settings needing deployment verification

- REDIS_SINGLE_USE_TICKETS=False and REDIS_TICKET_FAIL_CLOSED=False are code defaults. Verify intended production values.
- CORS origins are localhost entries in backend/app/main.py. Production origins are not configured there.
- Local environment is development/debug; it does not establish production readiness.

## Other open product proposals

1. The documented auth path is /api/v1/auth/login, matching the existing backend route and frontend client. The API contract inventory now includes all 31 HTTP OpenAPI path templates; continue to keep it synchronized.
2. G09 price/availability conflict and transaction ordering policy is approved above; its implementation remains stage-gated.
3. G18 initial shared-rate-limit values and fail-closed outage policy are approved above; implementation remains stage-gated.
4. G10 immediate assignment-revocation behavior is approved above; implementation remains stage-gated.
5. G19 production architecture is specified above and in docs/PRODUCTION_READINESS.md; target-specific CORS, TLS and deployment settings remain open pending target approval.
6. Clarify whether existing Super Admin shell is accepted scaffolding or an unplanned artifact; do not remove or expand it without approval.
7. No additional product decision is needed for the confirmed order-confirmation amount mismatch; the approved fix uses `unit_price` and `subtotal`, and post-fix browser confirmation passed at mobile width.

## Verification decisions for the current checkpoint

- Final full standard regression passed 48/48 suites, 1,212 checks, 0 failures, exit 0 on the isolated test DB. Historical reports with other totals remain unverified.
- Browser Gate 11 exercised post-fix customer, staff, admin screens, protected routes, responsive layouts, order amounts, cancellation and live tracking. Token expiry now has browser evidence; G06/G11 remain PARTIAL pending submitted admin CRUD scenarios.
- Live Redis multi-process Gate 16 passed on the user-approved isolated loopback Memurai process. The installed service/config/data were left untouched.
- Local dashboard queue metrics matched the isolated database/API snapshot. CORS was verified only for the local runtime; this is not production readiness evidence.
- Readiness remains NOT READY while these and other mandatory verification items remain open.

No architectural implementation approach beyond the approved policy requirements above is authorized without its own stage approval.

## Approved pre-Milestone 10 policies (2026-11-30)

The following policies were explicitly approved for implementation and verification. They do not authorize Milestone 10 implementation or bypass the one-stage-at-a-time approval workflow.

### G09 — Checkout price and availability

- Checkout must include the item unit prices the customer confirmed. The server compares them with current authoritative menu prices and returns HTTP 409 with current item information when prices differ; the customer must reconfirm before a new order is accepted.
- If any requested item or its category is unavailable, reject the complete order with HTTP 409 and current availability information. Do not partially create an order or allocate a token.
- Never accept client price as authoritative or silently alter the payable total. PostgreSQL menu values remain authoritative; item snapshots, Decimal totals, atomic token allocation, transaction rollback, idempotency, and historical order immutability remain required.
- Concurrent menu price, menu availability, category availability, and checkout operations need explicit transaction ordering and deterministic tests. A checkout is valid only against the locked, server-read state that it validates.

### G10 — Staff assignment revocation

- Once an assignment revocation commits, subsequent REST authorization must reject that scope. Existing live WebSocket subscriptions must be removed or invalidated across workers; reconnect must re-read current authorization.
- Revocation must not remove unrelated active assignments, enable cross-worker event leakage, or alter historical order/session records.
- Add deterministic tests for revocation concurrent with REST authorization, WebSocket event delivery, and reconnect. Define the effective point as the successful revocation transaction commit; post-commit requests/events must enforce the new scope.

### G18 — Initial rate limits

- Initial configurable limits are: login 5/minute per IP and account; token refresh 10/minute per session; order creation 10/minute per customer; authenticated reads 120/minute per user; administrative mutations 30/minute per administrator; WebSocket connection attempts 10/minute per user/IP.
- HTTP limited requests return 429 with retry information. Enforcement is shared across workers wherever applicable. A Redis outage must never silently disable a security-critical limit; limited endpoints fail closed with a service-unavailable response (and WebSocket attempts are rejected) until enforcement is available.
- Account and user identifiers must be normalized or keyed without exposing credentials/PII in Redis keys. Client-supplied forwarded IP headers are not trusted unless the direct peer is explicitly configured as a trusted proxy. Limit behavior must consider shared NATs and legitimate idempotent order retries.
- No token-refresh route currently appears in the contract; its limit is dormant until such a route exists. The proposed limits are initial policy values, not certified peak-hour capacity. Any measured capacity issue or policy deviation needs review and approval before deployment.

### G19 — Provider-independent production specification

- The proposed deployment shape is React/Vite static frontend, multi-worker FastAPI, PostgreSQL system of record, Redis distributed runtime, HTTPS reverse proxy, environment-based settings, managed secrets, restricted CORS, security headers, health checks, structured logs, and documented PostgreSQL backup/recovery.
- Local verification may validate configuration parsing, safe startup validation, headers, CORS, health behavior, and backup/recovery procedures without connecting to or changing production infrastructure. No hosting purchase, public deployment, or production credential is authorized. G19 cannot PASS without an approved target and required live verification.
