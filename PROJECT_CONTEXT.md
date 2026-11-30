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

`docs/API_CONTRACT.md` was reconciled for the approved order-remediation scope: customer/staff order paths, idempotency request header and response behavior, `is_replayed`, and the canonical `unit_price` / `subtotal` item fields now match backend routes/schemas and the frontend caller. A broader endpoint-by-endpoint audit remains. `OrderConfirmation.jsx` now uses those fields through a formatter; regression coverage verifies valid decimal strings and safe invalid-value fallbacks. Post-fix browser confirmation remains pending because computer-use browser access was unavailable.
## Redis and WebSockets

Redis manager handles Pub/Sub fanout, reconnect/backoff, bounded in-process event deduplication, and optional single-use ticket tracking. Pub/Sub is ephemeral, not durable; PostgreSQL remains authoritative. WebSocket tickets are short-lived JWTs; active-user status is checked at connection time. Connection tracking is process-local. A Memurai 8.2.1 process was observed on loopback port 6379 with default snapshot settings; it was left untouched. The test-only non-default port did not start. The guarded multi-worker harness is now assertion-based and will not claim success when Redis is absent. Cross-worker delivery, reconnect, revocation and account-change behavior remain unverified.
## Testing and evidence

The runner lists 46 standard suites: 44 backend scripts and 2 frontend utility suites; the real two-worker Redis harness is optional. Several backend scripts connect to `127.0.0.1:8000`; full runs require that API to target the isolated test DB. Final 2026-11-30 full regression passed 46/46 suites and 1,202 checks, exit 0, using process-scoped `DEBUG=False`, UTF-8 console settings and `sqms_test_codex_20261130`. The order amount utility's five checks are included. The final production build succeeded (100 modules) with a 515.35 kB minified JS chunk warning. Gate 11 post-fix browser retest is pending due unavailable browser control. Gate 16 remains blocked: a persistent default listener was left untouched and no isolated listener was available.
Status terms: **Implemented (source observed)** means code paths exist, not runtime pass; **Partially implemented** means scaffolding/limited behavior; **Planned** means in supplied spec only; **Unverified** means evidence is insufficient or dynamic validation was not run.
