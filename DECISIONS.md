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
- Current source implements this policy. Regression covers price conflict, unavailable multi-item cart rejection, idempotent behavior, rollback, and a deterministic price-edit race. Availability/category concurrent interleavings are not all independently barrier-tested; see G09 in `VERIFICATION_GATES.md`.

## Approved G10 — Assignment revocation

- A committed revocation must affect subsequent REST requests immediately, invalidate existing sockets across workers, and be rechecked during reconnect. Preserve unrelated assignments and historical records; prevent cross-worker event disclosure.
- Current source publishes a post-commit invalidation event, closes affected user sockets in subscribed workers, checks active assignment at staff WebSocket handshake, and rechecks staff scope before event delivery.
- Live cross-worker revocation and stale-recipient races remain unverified in this closure because the current live Redis harness was skipped. REST revocation assertions pass; see G10/G16.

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

Use shared Redis enforcement across workers. Applicable HTTP requests return 429 with `Retry-After`; Redis failure returns fail-closed 503 with retry information. WebSocket attempts are rejected with close code 1013 when over limit or enforcement is unavailable. Trust forwarded IP only from explicitly configured proxy peers. Hash identity components in Redis keys. Repeated requests with the same order idempotency key do not consume extra order quota while normal ownership/fingerprint rules remain in force. These are initial values; peak-hour capacity review is still required. Current deterministic fake-Redis tests pass; live shared-worker verification is pending.

## Approved G19 — Provider-independent production architecture

React/Vite production frontend; multi-worker FastAPI; PostgreSQL; Redis; HTTPS reverse proxy; environment configuration and managed secrets; restricted CORS; security headers; health/readiness checks; structured redacted logging; and documented database backup/recovery. No provider, target, credentials, purchase, public deployment, or external infrastructure change is approved. G19 stays blocked until a target is approved and target-specific deployment, restore, security and capacity checks pass.

## Other open requirements

- The auth path and all 31 HTTP OpenAPI path templates are recorded in `docs/API_CONTRACT.md`; keep it source-verified.
- Review G18 thresholds against measured peak-hour traffic.
- The existing Super Admin UI is placeholder scaffolding; do not remove or expand it without approval.

## Current evidence decision (2026-12-01)

- Historical baseline: 48/48 suites and 1,212 checks passed; earlier Gate 16 live two-worker harness passed. These predate the current G09/G10/G18 additions and remain historical evidence.
- Current runner: 47/50 suites, 1,207 passed checks, 12 failed checks, exit 1. The three failing suites require live Redis Pub/Sub delivery. User elected to skip live Redis verification; failures are not waived.
- G18 deterministic policy suite: 7/7 checks passed using fake Redis. Current live Gate 16 harness not run.
- Production build passed (100 modules; 516.95 kB minified JS chunk warning). Browser host unavailable; no current browser CRUD submission or post-G09 check.
- Verified worktree was committed locally as `4e1d484`; no remote operation was performed.
- Previous request to an unknown pre-existing API on port 8000 leaves G15 partial pending operator review. No cleanup was performed against that service.
- Current readiness is **NOT READY**. Do not begin Milestone 10.

## Consolidated pre-Milestone 10 authorization (2026-11-30)

The user authorized continuous work within the documented pre-M10 scope: G09, G10, G18, G06/G11, applicable G16, locally achievable G19, and other pre-M10 closure requirements. This does not authorize Milestone 10 implementation, destructive changes to user/development data, migrations, system-wide installation/service/OS changes, unapproved architecture or policy changes, paid/external infrastructure, public deployment, or remote Git operations. Separate approvals remain required outside this bounded authorization.
