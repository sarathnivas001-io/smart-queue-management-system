# SQMS Project Context

## Purpose and architecture

SQMS is a Smart Queue Management System for multi-canteen ordering, queue/session operation, staff workflows, and customer order tracking. It is a modular monolith: React/Vite frontend and FastAPI backend, PostgreSQL as authoritative storage, Redis Pub/Sub and WebSockets for realtime events. Current application flows serve customers, staff, and canteen administrators. A protected Super Admin shell exists, but its visible page is placeholder content; global Super Admin features are not established by this inspection.

This file records source observations, not production certification.

## Repository map

- frontend/src/App.jsx: route tree and role-based route wrappers.
- frontend/src/pages, layouts, components, context, hooks, services: React application organized by role/domain.
- backend/app/main.py: FastAPI app, CORS, lifespan, router registration.
- backend/app/routers: auth, canteens/counters, menu, staff, queue, orders, sessions, WebSocket ticket/socket.
- backend/app/services: business logic, persistence operations, event publication.
- backend/app/models, schemas, core: SQLAlchemy entities, Pydantic contracts, settings, security/RBAC, Redis/WebSocket managers.
- backend/alembic/versions: two visible migrations (initial schema; order request-fingerprint addition).
- docs/API_CONTRACT.md: API/data conventions; authentication path corrected to match route/client, with full contract reconciliation pending.
- backend/run_all_tests.py: consolidated test runner.
- stage9_10_7_prompt.txt and stage_9_10_7_prompt.txt: historical implementation prompt copies, not result reports.

## Technology and environment

Frontend: React 18, React DOM, React Router 7, Vite 6, React plugin. First-party code uses JavaScript/JSX and native fetch through a shared API helper. package.json defines dev/build/preview only; no test or lint script. A standalone Node pagination utility suite exists.

Backend: Python FastAPI, Pydantic v2/settings, SQLAlchemy async ORM, asyncpg, Alembic, PostgreSQL, Redis async client, python-jose JWT, Argon2 password hashing. backend/requirements.txt is the pinned backend dependency file; root requirements.txt is a separate broad environment list.

backend/app/core/config.py requires DATABASE_URL and SECRET_KEY, reads backend .env/process environment, and defines Redis/event/security flags. frontend/.env.example documents Vite API, backend, and WebSocket URLs. Local .env files exist and are ignored; their secret values are intentionally omitted. The development config targets `sqms_db`; for the 2026-11-30 verification, commands and a separate test API used isolated `sqms_test_codex_20261130` without changing the development DB. A process-level `DEBUG=release` value was overridden per command with `DEBUG=False`. Production secret validation rejects selected placeholders and short secrets. CORS origins in backend/app/main.py are hardcoded to localhost frontend origins. Production configuration is unverified.

## Roles and implemented source behavior

Global roles: CUSTOMER, STAFF, CANTEEN_ADMIN, SUPER_ADMIN. Assignment roles: MANAGER, OPERATOR, CASHIER (backend/app/models/enums.py). Authorization dependencies resolve current users from PostgreSQL and enforce role plus canteen/counter assignment scope (backend/app/core/deps.py). Staff management protects MANAGER assignment changes (backend/app/services/staff_service.py). Backend authorization is authoritative; frontend guards are not security boundaries.

Source implements customer registration/login/profile; canteen/counter discovery and administration; category/menu operations; staff assignment/discovery; service sessions; queue state/serving-token progression; order creation/retrieval/cancellation/transitions; WebSocket ticket issuance and socket endpoints. Order code reads price/availability server-side, calculates Decimal totals, fingerprints idempotent requests, stores item snapshots, and commits order/items with atomic token allocation. Dynamic behavior still requires isolated tests.

Frontend contains customer browse/cart/order history/tracking; staff queue/order; canteen-admin management screens; route guards; auth/cart/staff/admin contexts; and WebSocket hooks. /super-admin is guarded by SUPER_ADMIN, but overview/canteens/users all render the same static SuperAdminHome. This is scaffolding, not global management functionality.

## Data and contracts

PostgreSQL-specific indexes/constraints and Alembic are used. Models cover users, canteens, counters, staff assignments, categories, menu items, sessions, orders, and order items. Prices use NUMERIC(10,2)/Decimal. Order items retain name, unit price and subtotal snapshots. Constraints include unique counter number/category/menu name, one active session per counter, unique token per session, idempotency key, cross-canteen composite foreign keys, and nonnegative/consistency checks.

queue_service.allocate_next_token performs an atomic update and does not commit independently. Order creation commits token/order/items in one transaction. Session close locks the session and checks nonterminal orders. These are code-path findings, not runtime passes.

docs/API_CONTRACT.md initially documented POST /api/v1/auth/token; it was corrected during the handover to /api/v1/auth/login to match backend/app/routers/auth.py and frontend/src/services/authService.js. Compare remaining contract entries endpoint-by-endpoint during a dedicated pass. Browser acceptance found the order confirmation reads `unit_price_snapshot` / `subtotal_price_snapshot`, while `OrderItemResponse` exposes `unit_price` / `subtotal`; the result is `NaN` for line amounts. The confirmed display defect is not fixed in this verification-only task.

## Redis and WebSockets

Redis manager handles Pub/Sub fanout, reconnect/backoff, bounded in-process event deduplication, and optional single-use ticket tracking. Pub/Sub is ephemeral, not durable; PostgreSQL remains authoritative. WebSocket tickets are short-lived JWTs; active-user status is checked at connection time. Connection tracking is process-local. Cross-worker delivery, reconnect, revocation and account-change behavior are not live-verified. REDIS_SINGLE_USE_TICKETS and REDIS_TICKET_FAIL_CLOSED default false; production values need explicit review. Local Redis probe found no listener; the optional multi-worker suite was not run because Redis and Docker were unavailable.

## Testing and evidence

The runner lists 45 standard suites (44 backend scripts and 1 frontend utility suite) and optionally one infrastructure suite. Backend scripts use configured PostgreSQL; several Stage 9 scripts also connect to API at 127.0.0.1:8000; multiple create/drop fixed test schemas or seed/delete rows. On 2026-11-30 the full default runner passed on the isolated DB: 45/45 suites, 1,196 pass checks, 0 failures, exit 0. Process-scoped `DEBUG=False`, `PYTHONUTF8=1`, and `PYTHONIOENCODING=utf-8` were used. The separate pagination test passed 19/19. The optional Redis suite was not run.

The 2026-11-30 Vite production build succeeded (99 modules transformed) with a 515.22 kB minified JS chunk warning; temporary output was removed. Browser customer acceptance against the isolated API verified login/logout, protected-route redirect, browse/menu/cart/order/token behavior. Admin/staff browser workflows, responsive layout, session expiry, WebSocket reconnect/reconciliation, and console errors remain unchecked. No live Redis multi-worker test was run.

Status terms: **Implemented (source observed)** means code paths exist, not runtime pass; **Partially implemented** means scaffolding/limited behavior; **Planned** means in supplied spec only; **Unverified** means evidence is insufficient or dynamic validation was not run.
