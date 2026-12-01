# SQMS Architectural Decisions and Constraints

This register distinguishes established constraints, approved policy, and open requirements.

## Confirmed architectural and data rules

| Decision | Basis |
|---|---|
| Preserve the existing modular monolith | React/Vite frontend; FastAPI/Python backend; PostgreSQL, async SQLAlchemy, and Alembic. |
| Frontend JavaScript/JSX only | User instruction and existing `.js`/`.jsx` source. |
| PostgreSQL is authoritative | Existing persistence and transaction design. Redis Pub/Sub is ephemeral runtime delivery, not durable application state. |
| Preserve order integrity | Decimal server-authoritative pricing, atomic token allocation, order/item snapshots, one transaction, idempotency, complete rollback, and immutable history. |
| Preserve backend authorization | Database-backed roles and assignment/resource scope are authoritative; frontend guards are not a security boundary. |
| Preserve staff history | Assignment revocation changes authorization and sockets, not historical orders, sessions, or assignment records. |
| Test only isolated environments | `AGENTS.md` requires a disposable `sqms_test_*` database and explicit loopback API on a non-default port. An earlier runner attempt contacted a pre-existing API on port 8000 whose database target is unknown; whether that request touched development data remains unresolved. |

## Approved G09 — Order price and availability

- Checkout submits the unit price shown to and confirmed by the customer. Server-side PostgreSQL price remains authoritative; a changed price returns structured HTTP 409 data and requires a fresh customer submission.
- Reject the whole order if an item or category is unavailable. Do not allocate a token or persist a partial order.
- Lock requested menu items and categories in deterministic ascending ID order. Validate scope, price and availability before token allocation. Preserve the single transaction for token/order/item snapshots, rollback, Decimal arithmetic, idempotency and historical integrity.
- Current source implements this policy. Targeted `backend/test_stage7_order_creation.py` passes with 23 pass markers and zero failures. It now tests checkout-first locking and update-first rejection for both item availability and category deactivation, with no partial order/token allocation when the change commits first. Price conflict, idempotency, rollback, snapshots and no-partial-order behavior remain covered.

## Approved G10 — Assignment revocation

- A committed revocation must affect subsequent REST requests immediately, invalidate existing sockets across workers, and be rechecked during reconnect. Preserve unrelated assignments and historical records; prevent cross-worker event disclosure.
- Current source publishes a post-commit invalidation event, closes affected user sockets in subscribed workers, checks active assignment at staff WebSocket handshake, and rechecks staff scope before event delivery.
- Current evidence reconciles the 44-check permission lifecycle suite and the previously successful 19-assertion live Gate 16 run. Cross-worker socket closure, revoked REST denial, reconnect revalidation, stale-recipient filtering and unrelated assignment retention passed. No additional G10 runtime verification was repeated in this continuation.

## Approved G18 — Rate-limit policy

Default sliding-window limits per 60 seconds:

| Operation | Scope | Limit |
|---|---|---:|
| Login | IP and normalized account | 5 |
| Token refresh | Session (dormant; no route exists) | 10 |
| Order creation | Authenticated customer | 10 |
| Authenticated reads | User | 120 |
| Administrative mutations | Administrator | 30 |
| WebSocket attempts | IP and validated user | 10 |

Use shared Redis enforcement across workers. Applicable HTTP requests return 429 with `Retry-After`; Redis failure returns fail-closed 503 with retry information. The application selects the 1013 close path when an attempt is over limit or shared enforcement is unavailable. Because this occurs before WebSocket acceptance, the current ASGI server exposes a 403 handshake refusal to clients; no socket or close frame is established. Trust forwarded IP only from explicitly configured proxy peers. Hash identity components in Redis keys. Repeated requests with the same order idempotency key do not consume extra order quota while normal ownership/fingerprint rules remain in force. These are initial configurable values. The deterministic policy suite passes 8/8, including fail-closed HTTP and WebSocket outage mapping. Live Gate 16 shared-worker login/read/admin quotas passed; current live outage probes returned HTTP 503 with `Retry-After: 5` for login, authenticated reads, order creation and admin mutations. A WebSocket ticket attempt during outage was refused at handshake (HTTP 403 because rejection occurred before acceptance); deterministic coverage verified the internal fail-closed 1013 close branch before ticket-store access. Peak-hour workload/capacity validation is a production release requirement; no traffic estimate is claimed. Token refresh remains dormant until a route exists.

## Approved G19 — Provider-independent production architecture

React/Vite production frontend; multi-worker FastAPI; PostgreSQL; Redis; HTTPS reverse proxy; environment configuration and managed secrets; restricted CORS; security headers; health/readiness checks; structured redacted logging; and documented database backup/recovery. No provider, target, credentials, purchase, public deployment, or external infrastructure change is approved. Per user decision on 2026-12-01, target-specific G19 verification is deferred to the production release milestone. G19 remains BLOCKED (never PASS) until a target is approved and deployment, TLS, secrets, CORS/security, health/logging, backup/restore, capacity and live checks pass.

## Other open requirements

- The auth path and HTTP OpenAPI path templates are recorded in `docs/API_CONTRACT.md`; the source currently exposes 39 path templates, including the dashboard, global user listing/status, role mutation, audit listing and canteen administrator assignment routes. This count was source-checked during Stage 10.7; keep it synchronized with future routes.
- Review G18 limits against measured peak-hour traffic before production release; required traffic and capacity inputs are currently unavailable.
- Super Admin functionality is authorized for Milestone 10 Stages 10.1 through 10.7 as recorded below.

## G15 incident evidence and operator procedure

The earlier regression attempt used a pre-existing API on `127.0.0.1:8000`. Read-only recovery identified these 22 historical suites configured to target that port:

`test_stage9_10_admin_flow.py`, `test_stage9_10_admin_mutation_concurrency.py`, `test_stage9_10_assignment_scope.py`, `test_stage9_10_cart_revalidation_pagination.py`, `test_stage9_10_category_management.py`, `test_stage9_10_counter_management.py`, `test_stage9_10_deactivation_lifecycle.py`, `test_stage9_10_full_workflow.py`, `test_stage9_10_menu_customer_integration.py`, `test_stage9_10_menu_management.py`, `test_stage9_10_order_mutation_integrity.py`, `test_stage9_10_pagination.py`, `test_stage9_10_security_matrix.py`, `test_stage9_10_session_concurrency.py`, `test_stage9_10_session_customer_staff_integration.py`, `test_stage9_10_session_management.py`, `test_stage9_10_staff_candidates.py`, `test_stage9_10_staff_management.py`, `test_stage9_10_staff_permission_lifecycle.py`, `test_stage9_10_websocket_security.py`, `test_stage9_9_gap_closure.py`, and `test_stage9_9_staff_flow.py`.

The exact completed requests, bodies, fixture IDs and service database could not be recovered. Current port 8000 has no listener; historical process command line and shell history were unavailable. Potential record categories include users, canteens, counters, staff assignments, categories, menu items, sessions, and orders/statuses. No cleanup or mutation was performed against the former service.

Operator steps: (1) identify the former API process configuration and database/cluster from service or IDE launch configuration, deployment environment, connection logs and audit records without exposing credentials; (2) correlate the run window and listed suites with API and database audit/backup logs; (3) read-only query the identified database for synthetic fixture names/IDs and timestamps from those suites, preserving output and backups; (4) report what is confirmed changed, confirmed unaffected, or still unknown. Do not delete, update, reset or remediate records without a separately reviewed and explicitly approved plan. Do not close G15 without sufficient evidence or an explicitly approved disposition.

## Readiness separation (2026-12-01)

- Milestone 10 development readiness is distinct from production release readiness. G04/G06/G11 browser acceptance is reported passed by the user. The user approved G15's indeterminate-impact disposition for development entry; the underlying operator incident remains open and all potentially affected records are preserved. Do not treat production-only G18 capacity review or G19 target checks as Milestone 10 development approvals.
- Production release remains blocked: G19 target-specific acceptance is deferred, G18 capacity must be reviewed against measured workload, and target-specific backup/restore, TLS, secrets, security, health/logging and live checks must be completed.

## Current evidence decision (2026-12-01)

- Historical 48/48-suite / 1,212-check pass is preserved. Latest full standard runner remains 50/50 suites, 1,233 checks, zero failures, exit 0; no repeat was run in this continuation.
- Targeted G09 order-creation suite after four new concurrency cases: exit 0; 23 pass markers, zero failures.
- Existing Gate 16 live run remains 19 assertions passed; it was not repeated. G10 status is reconciled to that evidence.
- G18 deterministic policy suite now passes 8/8. Live outage verification returned 503/Retry-After 5 for login (3 consecutive attempts), authenticated reads, order creation and admin mutations. Live WebSocket outage refused the handshake HTTP 403 before acceptance; the deterministic test verifies the internal 1013 failure branch. Temporary Redis/API processes stopped; exactly two synthetic test users from the expanded probe were removed after confirming zero orders, and no other rows were changed.
- The targeted live WebSocket security suite passed 16/16 against isolated API, test DB and Redis. Only its existing `InvalidStatusCode` deprecation warning was emitted.
- User reported 26/26 manual browser checks passed: customer workflow 3/3, price reconfirmation 6/6, staff workflow 6/6, administrator CRUD 7/7, and authorization/isolation 4/4. Record as user-performed evidence; the agent could not independently observe the browser. The prior successful production build remains applicable because no frontend build inputs changed.
- QA browser testing used a newly created `sqms_test_qa_20261201` database with synthetic accounts and fixtures. The database and resulting acceptance data are retained; no cleanup was performed. Task-owned QA API/frontend processes were stopped after the user reported completion.
- G15's development-entry gate is PASS by user-approved indeterminate-impact disposition dated 2026-12-01. Current frontend/backend local configuration and the existence of candidate DB `sqms_db` are leads only; they do not prove the former port-8000 API used that database. The underlying incident remains open; no potentially affected data was queried or modified, and no cleanup/remediation is authorized.
- G19 remains BLOCKED and deferred to production release. The user authorized Stage 10.1 after the pre-M10 prerequisites were satisfied; this does not authorize implementation of later stages.

## Consolidated pre-Milestone 10 authorization (2026-11-30)

The user authorized continuous work within the documented pre-M10 scope: G09, G10, G18, G06/G11, applicable G16, locally achievable G19, and other pre-M10 closure requirements. This does not authorize Milestone 10 implementation, destructive changes to user/development data, migrations, system-wide installation/service/OS changes, unapproved architecture or policy changes, paid/external infrastructure, public deployment, or remote Git operations. Separate approvals remain required outside this bounded authorization.


## Approved Milestone 10 scope (2026-12-01)

The user approved sequential implementation of Stages 10.1 through 10.7. No routine intermediate approval is required within the stated scope. Do not begin Milestone 11.

- **Global dashboard:** authoritative backend metrics for canteens, counters, users, queues and orders; order value must never be described as payments collected. Provide manual refresh and configurable polling; avoid new real-time infrastructure.
- **Canteen lifecycle:** list/search/filter/create/edit/activate/deactivate; no permanent deletion. Deactivation must return HTTP 409 while active sessions or outstanding orders exist. Preserve all related and historical records; do not cascade or implicitly mutate queue/order state.
- **Global users:** paginated listing, search, role filtering and account status management using only necessary administrative fields. Never expose password hashes, credentials, tokens or secrets. Preserve existing roles and resource isolation; no impersonation.
- **Super Admin governance:** provide secure bootstrap without hardcoded credentials; server-authorize privileged grants; require recent authentication or approved reauthentication for sensitive operations; prevent unauthorized privilege escalation; protect the last active Super Admin under concurrent mutations; preserve transaction consistency. The implemented sensitive-role window is 300 seconds from token `iat`; first-admin bootstrap requires explicit one-time environment opt-in, interactive password entry and typed confirmation. Role changes serialize with PostgreSQL transaction advisory lock ID 1042716.
- **Administrator assignment:** controlled canteen-admin assignment and revocation, current permission checks, existing cross-worker revocation infrastructure, unrelated assignments and history preserved.
- **Audit:** capture actor, action, target, timestamp and outcome for privileged mutations, roles, assignments, account status and canteen lifecycle. Ordinary application users cannot modify audit records. Exclude credentials, tokens and unnecessary sensitive information. No automatic retention deletion is authorized.
- **Sensitive sessions:** revalidate permissions after privilege changes and revoke affected sessions/subscriptions where required; backend authorization is authoritative.
- **Production deferral:** target-specific G19 deployment checks and measured-workload rate-limit capacity validation remain production release requirements. G19 remains BLOCKED and is not a development milestone completion gate.
- **G15:** preserve the approved indeterminate-impact development disposition. `sqms_db` remains an unconfirmed candidate; do not claim no impact, inspect/mutate/clean potentially affected records, or close the underlying operator incident without sufficient evidence.
