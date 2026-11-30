# SQMS Architectural Decisions and Constraints

This register separates existing constraints from proposals that still need user approval.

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

## Proposals requiring approval

1. The documented auth path is /api/v1/auth/login, matching the existing backend route and frontend client. The API contract inventory now includes all 31 HTTP OpenAPI path templates; continue to keep it synchronized.
2. Define behavior when menu price/availability changes during order submission, then add a targeted isolated race test. No serialization policy is assumed.
3. Define rate-limit requirements and whether enforcement belongs in app or approved upstream gateway.
4. Define expected WebSocket revocation behavior/window for account or assignment changes.
5. Confirm production CORS origins and Redis single-use/fail-closed policy.
6. Clarify whether existing Super Admin shell is accepted scaffolding or an unplanned artifact; do not remove or expand it without approval.
7. No additional product decision is needed for the confirmed order-confirmation amount mismatch; the approved fix uses `unit_price` and `subtotal`, and post-fix browser confirmation passed at mobile width.

## Verification decisions for the current checkpoint

- Final full standard regression passed 48/48 suites, 1,212 checks, 0 failures, exit 0 on the isolated test DB. Historical reports with other totals remain unverified.
- Browser Gate 11 exercised post-fix customer, staff, admin screens, protected routes, responsive layouts, order amounts, cancellation and live tracking. Gate 11 remains PARTIAL for browser token expiry and admin CRUD submission.
- Live Redis multi-process Gate 16 passed on the user-approved isolated loopback Memurai process. The installed service/config/data were left untouched.
- Local dashboard queue metrics matched the isolated database/API snapshot. CORS was verified only for the local runtime; this is not production readiness evidence.
- Readiness remains NOT READY while these and other mandatory verification items remain open.

No new architectural decision is approved by this document.
