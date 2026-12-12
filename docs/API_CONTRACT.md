# SQMS — Authoritative API Contract & Architecture Reference

This document establishes the authoritative, source-verified API contracts, database schema conventions, authorization policies, and route architectures for the **Smart Queue Management System (SQMS)**.

---

## 1. Primary Data Conventions & Identifier Types

- **Identifier Types**: All primary keys across all models are **Integer** (`int`, 64-bit autoincrementing integers):
  - `canteen_id`: `int`
  - `counter_id`: `int`
  - `session_id`: `int`
  - `category_id`: `int`
  - `menu_item_id`: `int`
  - `order_id`: `int`
  - `user_id`: `int`
  - `assignment_id`: `int`
- **Currency Convention**: Indian Rupee (**INR**, `₹`).
- **Monetary Precision**: All prices, subtotals, and total amounts are stored using PostgreSQL `NUMERIC(10, 2)` and handled as Python `Decimal` / string decimals (`"12.50"`). Floating point math is never used for authoritative comparisons.
- **Preparation Time Field**: `preparation_time_minutes` (Integer, 1–180 minutes).
- **Food Image URL**: `image_url` (Nullable `VARCHAR(500)`).

---

## 2. Enums and Statuses

### UserRole (Global Identity Role)
- `CUSTOMER`: End-user customer who browses canteens, adds items to cart, places orders, and tracks progress.
- `STAFF`: Operational kitchen or counter staff member.
- `CANTEEN_ADMIN`: Administrator managing designated canteens, counters, staff, categories, menus, and service sessions.
- `SUPER_ADMIN`: System-wide administrator with unrestricted cross-canteen and global provisioning privileges.

> Milestone 10 adds global administrative capabilities in stages. Existing capabilities remain as documented below; new routes are listed in the Milestone 10 contract section. Authorization is enforced by database-backed Super Admin role checks.

### StaffRole (Operational Assignment Role)
- `MANAGER`: Administrative lead for canteen or counter. If held by `CANTEEN_ADMIN`, permits canteen/counter management. If held by `STAFF`, permits queue supervision and order fulfillment, but **strictly forbids** administrative mutations.
- `OPERATOR`: Operational kitchen/counter staff permitted to advance queue tokens (`serve-next`), prepare orders (`IN_PREPARATION`), mark ready (`READY_FOR_PICKUP`), and complete orders (`COMPLETED`).
- `CASHIER`: Front-of-house staff permitted to view queues and order details, but **strictly forbidden** from operational mutations (`serve-next` or status changes return HTTP 403).

### SessionStatus (Counter Service Session Lifecycle)
- `SCHEDULED`: Session created but not yet active.
- `ACTIVE`: Session currently open for order intake and queue token progression.
- `PAUSED`: Session temporarily suspended.
- `CLOSED`: Session safely terminated. **Note:** The database enum value is `CLOSED`, NOT `COMPLETED`.

### OrderStatus (Order Lifecycle)
- `PENDING`: Initial state upon successful order commit.
- `PLACED`: Order placed in queue.
- `IN_PREPARATION`: Order accepted by kitchen staff for cooking/assembly. (**Note:** NOT `PREPARING`).
- `READY_FOR_PICKUP`: Order ready at the counter for customer pickup. (**Note:** NOT `READY`).
- `COMPLETED`: Order successfully delivered to the customer.
- `CANCELLED`: Order cancelled by customer (only allowed while `PENDING`) or invalidated.

---

## 3. Database Uniqueness & Integrity Constraints

1. **Menu Item Uniqueness**: `uq_canteen_counter_item_name` on `(canteen_id, counter_id, name)`. Case-sensitive.
2. **Category Uniqueness**: Unique constraint on `(canteen_id, name)`.
3. **Counter Number Uniqueness**: Unique constraint on `(canteen_id, counter_number)`.
4. **Staff Assignment Partial Uniqueness**: Unique index on active assignments `(canteen_id, user_id, counter_id)` where `is_active = True`.
5. **Session Uniqueness**: Partial unique index ensuring at most one `ACTIVE` session per counter.
6. **Order Idempotency**: Unique constraint on `orders.idempotency_key`.

---

## 4. Authentication & Authorization Policies

### Multi-Dimensional RBAC Rules
- **Global Role vs. Operational Assignment**: A user's global role (`UserRole`) and operational assignment role (`StaffRole`) are distinct dimensions.
  - Administrative endpoints (canteen profile updates, counter management, staff management, category management, menu management, session start/close) require `allowed_roles=[SUPER_ADMIN, CANTEEN_ADMIN]` and `allowed_staff_roles=[MANAGER]`.
  - A user with global role `STAFF` possessing an operational `MANAGER` assignment receives **HTTP 403 Forbidden** if attempting administrative mutations.
- **Protected MANAGER Assignments**:
  - `CANTEEN_ADMIN` cannot create, promote, demote, reassign, deactivate, or reactivate any assignment with `staff_role=MANAGER`.
  - Only `SUPER_ADMIN` can assign or modify `MANAGER` roles.
  - Attempting to modify a protected `MANAGER` without `SUPER_ADMIN` privileges returns **HTTP 403 Forbidden**.
- **Scope Precedence**:
  - For counter operations, explicit counter-specific assignment (`counter_id == request_counter_id`) strictly takes precedence over canteen-wide assignment (`counter_id IS NULL`).
  - For canteen-wide operations (profile update, counter creation, staff assignment, category creation), `require_canteen_wide=True` strictly requires an active assignment with `counter_id IS NULL`. Counter-specific managers receive **HTTP 403 Forbidden**.

---

## 5. Endpoints Reference

### Authentication
- `POST /api/v1/auth/login`
  - Form Data: `username`, `password`.
  - Returns: `{ access_token, token_type: "bearer" }`.
- `POST /api/v1/auth/register`
  - Body: `{ email, password, full_name }` (`extra="forbid"`).
  - Returns: Public user representation (role is strictly `CUSTOMER`).
- `GET /api/v1/auth/me`
  - Headers: `Authorization: Bearer <token>`
  - Returns: Current authenticated user details.

### Canteen & Counter Management
- `GET /api/v1/canteens`
  - Query: `page` (default 1, >=1), `size` (default 20, 1–100), optional `search` (name/code/location, 1–100 characters), and optional `is_active` boolean.
  - Customer: Returns only active canteens. Admin: Returns all managed canteens.
- `GET /api/v1/canteens/{canteen_id}`
  - Returns: Canteen details.
- `PATCH /api/v1/canteens/{canteen_id}`
  - Allowed: `SUPER_ADMIN`, `CANTEEN_ADMIN` (canteen-wide Manager).
  - Body: `{ name?, location?, opening_time?, closing_time?, is_active? }`.
  - Deactivation (`is_active: false`) returns HTTP 409 while any service session is ACTIVE or any order is in `PENDING`, `PLACED`, `IN_PREPARATION`, or `READY_FOR_PICKUP`. The canteen row is locked while checking and applying the lifecycle change. Service-session creation takes the same canteen lock, preventing a session-start/deactivation race. No related records are cascaded or deleted.
- `GET /api/v1/canteens/{canteen_id}/counters`
  - Returns: Paginated list of counters.
- `GET /api/v1/canteens/{canteen_id}/counters/{counter_id}`
  - Returns: Counter details; the counter must belong to the specified canteen.
- `POST /api/v1/canteens/{canteen_id}/counters`
  - Allowed: `SUPER_ADMIN`, `CANTEEN_ADMIN` (canteen-wide Manager).
  - Body: `{ name, counter_number, is_active }`.
- `PATCH /api/v1/canteens/{canteen_id}/counters/{counter_id}`
  - Allowed: `SUPER_ADMIN`, `CANTEEN_ADMIN` (Manager for that counter or canteen-wide).

### Staff Management
- `GET /api/v1/canteens/{canteen_id}/staff`
  - Allowed: `SUPER_ADMIN`, `CANTEEN_ADMIN` (canteen-wide Manager).
- `GET /api/v1/canteens/{canteen_id}/staff/me`
  - Allowed: Authenticated staff member. Returns their active assignments in this canteen.
- `GET /api/v1/canteens/{canteen_id}/staff/candidates?email={exact_email}`
  - Route path: `GET /api/v1/canteens/{canteen_id}/staff/candidates`; `email` is a required query parameter (exact match), not part of the path.
  - Allowed: `SUPER_ADMIN`, `CANTEEN_ADMIN` (canteen-wide Manager).
  - Excludes: Inactive users, `CUSTOMER` users, and `SUPER_ADMIN` users.
- `POST /api/v1/canteens/{canteen_id}/staff`
  - Allowed: `SUPER_ADMIN` (all roles), `CANTEEN_ADMIN` (`OPERATOR` and `CASHIER` only).
  - Body: `{ user_id, counter_id, staff_role }`.
- `PATCH /api/v1/canteens/{canteen_id}/staff/{assignment_id}`
  - Allowed: `SUPER_ADMIN` (all modifications), `CANTEEN_ADMIN` (non-manager modifications).
  - Assignment changes commit in PostgreSQL before an `assignment.revoked` event is published for the affected user; workers close that user's existing sockets. Staff event dispatch also rechecks current database assignment scope. Reconnection validates that an active staff assignment still exists.
- `GET /api/v1/canteens/{canteen_id}/staff/{assignment_id}`
  - Returns: One assignment in the specified canteen, subject to canteen staff scope.

### Categories & Menu Items
- `GET /api/v1/canteens/{canteen_id}/categories`
  - Query: `page` (default 1, >=1), `size` (default 20, 1–100). Returns `{ items, total, page, size, pages }`.
- `GET /api/v1/canteens/{canteen_id}/categories/{category_id}`
  - Returns: Category details scoped to the canteen.
- `POST /api/v1/canteens/{canteen_id}/categories`
  - Allowed: `SUPER_ADMIN`, `CANTEEN_ADMIN` (canteen-wide Manager).
- `PATCH /api/v1/canteens/{canteen_id}/categories/{category_id}`
  - Allowed: `SUPER_ADMIN`, `CANTEEN_ADMIN` (canteen-wide Manager).
- `GET /api/v1/canteens/{canteen_id}/items`
  - Query: `category_id`, `counter_id`, `is_available`, `page`, `size`.
- `GET /api/v1/canteens/{canteen_id}/items/{item_id}`
  - Customer: Returns item if active and available. Staff/Admin: Returns item details.
- `POST /api/v1/canteens/{canteen_id}/items`
  - Allowed: `SUPER_ADMIN`, `CANTEEN_ADMIN` (Manager for target counter).
  - Body: `{ category_id, counter_id, name, price, is_available?, preparation_time_minutes?, image_url? }`.
- `PATCH /api/v1/canteens/{canteen_id}/items/{item_id}`
  - Allowed: `SUPER_ADMIN`, `CANTEEN_ADMIN` (Manager for item's counter).
- `GET /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions`
  - Query: optional `status`, plus `page` (default 1) and `size` (default 20, maximum 100). Customers see active sessions; staff access follows active assignment scope.
- `GET /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}`
  - Returns: Session details only when it belongs to the specified counter and the caller may access its scope.

### Service Sessions & Queue
- `POST /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions`
  - Allowed: `SUPER_ADMIN`, `CANTEEN_ADMIN` (Manager).
  - Body: `{ session_name }`.
- `GET /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/active`
  - Returns: Current active session or HTTP 404.
- `PATCH /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/close`
  - Allowed: `SUPER_ADMIN`, `CANTEEN_ADMIN` (Manager).
  - Pre-condition: All orders in session must be in terminal status (`COMPLETED`, `CANCELLED`). If unfinished orders exist, returns **HTTP 409 Conflict**.
- `GET /api/v1/canteens/{canteen_id}/counters/{counter_id}/queue`
  - Returns: Current queue status for the counter. The session identifier is not in this route; authorization is checked against the counter and the caller's assignment.
- `POST /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/serve-next`
  - Allowed: Assigned staff (`MANAGER`, `OPERATOR`). CASHIER receives HTTP 403.
  - Body: `{ expected_current_token: int }`.

### Customer Orders
- `POST /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/orders`
  - Allowed: Any active authenticated user.
  - Header: required `Idempotency-Key` (trimmed, 1–100 characters). The current router does not accept `X-Idempotency-Key` as an alias.
  - Body: `{ items: [{ menu_item_id: int, quantity: int, confirmed_unit_price: decimal-string, notes?: str }], special_instructions?: str }`.
  - `confirmed_unit_price` is the amount the customer saw and affirmatively submitted. It is a comparison value only; PostgreSQL menu pricing remains authoritative. A missing value is rejected by request validation.
  - Transactional Semantics: Locks requested menu-item and category rows in ascending ID order, validates session/canteen/counter ownership, availability and confirmed prices, then allocates the token and persists the order and immutable name/price snapshots in one transaction. Catalog edits that commit first cause checkout to conflict; catalog edits that wait for checkout take effect after that order commits.
  - Price drift returns **HTTP 409** with `{ detail: { code: "PRICE_CHANGED", message, items: [{ menu_item_id, name, confirmed_unit_price, current_unit_price, is_available, category_is_active }] } }`. The client must present the updated total and require a fresh customer submission.
  - Any unavailable item or inactive category returns **HTTP 409** with the same item shape and `code: "ITEM_UNAVAILABLE"`. No partial order or token is created.
  - Price/availability conflicts are checked before token allocation. Database errors during token/order/item persistence roll back the complete transaction.
  - Response: `OrderResponse` (HTTP 201 for creation, HTTP 200 for an idempotent replay). `is_replayed` is false for new orders and true for replayed orders.
  - Idempotent Replay: Retrying with identical key and payload (including each confirmed price) returns the existing committed order without allocating a second token, even if the catalog has since changed. Reuse with conflicting payload/user returns HTTP 409.
  - A new order targeting an existing session that is no longer ACTIVE returns **HTTP 409 Conflict**. A nonexistent session remains HTTP 404; the nested route preserves counter/session mismatch and resource-concealment responses. A valid idempotent replay is resolved before session-state rejection and remains HTTP 200 after closure.
- `GET /api/v1/orders/{order_id}`
  - Response: `OrderResponse`. Customer access is limited to own orders; `SUPER_ADMIN` may view any order; staff uses the nested session route for assigned counter scope.
- `GET /api/v1/orders/me`
  - Customer order history, newest first. Query: `page` (default 1, >=1), `size` (default 20, 1–100), optional `status`. Response: `{ items: OrderResponse[], total, page, size, pages }`.
- `POST /api/v1/orders/{order_id}/cancel`
  - Customer can cancel own order while `PENDING` or `PLACED`; optional body `{ cancellation_reason?: string }`. Returns updated `OrderResponse`; unavailable transitions return HTTP 409.
- `GET /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/orders`
  - Assigned staff, canteen managers, and super admins; query `page`, `size`, optional `status`. Returns `{ items: OrderResponse[], total, page, size, pages }`, oldest first.
- `GET /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/orders/{order_id}`
  - Staff-scoped order detail. Returns `OrderResponse`.
- `PATCH /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/orders/{order_id}/status`
  - Allowed: Assigned `MANAGER` or `OPERATOR`.
  - Body: `{ status: "IN_PREPARATION" | "READY_FOR_PICKUP" | "COMPLETED" | "CANCELLED", cancellation_reason?: string }`.
  - Returns the updated `OrderResponse`; invalid lifecycle transition returns HTTP 409.

### Root, health and WebSocket authentication
- `GET /` returns the API welcome payload.
- `GET /health` returns application process health; it does not prove PostgreSQL or Redis readiness.
- `GET /health/live` returns `{"status":"live"}` when the process can respond. It does not query PostgreSQL or Redis.
- `GET /health/db` runs a database connectivity check and returns HTTP 503 when PostgreSQL is unavailable.
- `GET /health/ready` returns `{"status":"ready","database":"connected","redis":"connected"|"degraded"}` after a bounded PostgreSQL check. Redis is mandatory when rate limiting is enabled or the environment is production; in that case a failed Redis ping returns HTTP 503. When Redis is optional, the response may report `degraded`.
- `GET /metrics` is omitted from OpenAPI and returns Prometheus text exposition only when `METRICS_ENABLED=true` and the peer IP is inside `METRICS_ALLOWED_NETWORKS`; otherwise it returns HTTP 404 (disabled) or 403 (not allowlisted). Exposure is disabled by default and restricted to loopback networks by the example configuration. Metrics belong to the individual process that served the request and contain no request IDs or raw request paths.
- `POST /api/v1/ws/ticket` requires a valid Bearer access token and returns `{ ticket, expires_in }`; the ticket expires after 60 seconds and is used as the `ticket` query parameter for a WebSocket connection.
- WebSocket connections are accepted at `/ws` and `/api/v1/ws` with `?ticket=<ticket>`. Invalid, expired, consumed, inactive-user, or staff-without-an-active-assignment tickets are rejected before connection acceptance. Single-use consumption and Redis outage behavior depend on `REDIS_SINGLE_USE_TICKETS` and `REDIS_TICKET_FAIL_CLOSED`. Browser handshakes must also send exactly one `Origin` matching `CORS_ALLOWED_ORIGINS` outside local development; missing, duplicate, or unconfigured origins are rejected before ticket processing. Origin validation mitigates cross-site WebSocket initiation and does not replace ticket authentication or authorization.
- With rate limiting enabled, WebSocket handshakes are limited by IP and, after signed-ticket validation, user. Excess attempts or unavailable shared protection trigger the application's 1013 close path before acceptance. Under the current ASGI server this is observed by the client as an HTTP 403 handshake refusal; no socket is established, no close frame is observable, and no HTTP 429 response is used.

### Shared rate limits

The Redis-backed sliding-window limits below are configurable and shared across workers. Defaults are per 60-second window:

| Operation | Limit key scope | Default |
|---|---|---:|
| `POST /api/v1/auth/login` | Direct client IP and normalized account | 5/minute |
| Token refresh | No refresh endpoint currently exists; limit is dormant | 10/minute/session |
| Order creation endpoints | Authenticated customer | 10/minute |
| Authenticated `GET`/`HEAD` under `/api/v1/` | Authenticated user | 120/minute |
| Authenticated administrative `POST`/`PUT`/`PATCH`/`DELETE` | Administrator user | 30/minute |
| WebSocket `/ws` and `/api/v1/ws` connection attempts | Client IP and validated user when available | 10/minute |

### Super Admin dashboard (Milestone 10.2)

- `GET /api/v1/super-admin/dashboard?window=24h|7d|30d|all`
  - Allowed: `SUPER_ADMIN` only, enforced by the backend.
  - `window` defaults to `30d`; values represent a rolling UTC interval for order summaries. `all` includes all retained orders.
  - Returns aggregate counts for total/active/inactive canteens, counters and users; user counts grouped by existing role; active service sessions; waiting orders in active sessions; order counts by current status; order value for non-cancelled orders; cancelled order value; selected window and snapshot timestamps.
  - Order amounts are order values only. They do not represent payments collected or settled.
  - Returns no user-level identity, contact or credential fields. Metrics are database-derived snapshots; the frontend provides manual refresh and optional polling.

### Super Admin governance and global users (Milestones 10.4 and 10.6)

- `POST /api/v1/super-admin/users` creates an active account at an explicitly selected global role (`CUSTOMER`, `STAFF`, `CANTEEN_ADMIN`, or `SUPER_ADMIN`). Requires an active Super Admin and a token issued within the previous 300 seconds. Body fields are `email`, `full_name`, `password`, and `role`; extra fields are rejected, email is normalized, and password length is 8–128 characters. Passwords use the existing Argon2 hashing and are never returned or written to the audit log. Returns a minimal user summary (HTTP 201); duplicate email returns HTTP 409. The account and `user.account_created` audit event commit in one transaction. Creating CANTEEN_ADMIN or STAFF does not create a canteen/staff assignment; those remain separate scoped workflows.
- `GET /api/v1/super-admin/users?page=1&size=50&search=...&role=...&is_active=...` returns a stable, paginated global user list. Search matches name or email; role/status filters are optional. The response contains only `id`, `email`, `full_name`, `role`, `is_active`, and `created_at`.
- `PATCH /api/v1/super-admin/users/{user_id}/role`
  - Allowed: active `SUPER_ADMIN` only; requires a valid access token issued within the previous 300 seconds. Sign in again before a sensitive role mutation if this window has elapsed.
  - Body: `{ "role": "CUSTOMER" | "STAFF" | "CANTEEN_ADMIN" | "SUPER_ADMIN" }`; extra fields are rejected.
  - Returns a minimal user summary (`id`, `email`, `full_name`, `role`, `is_active`, `created_at`); no phone, hash, token or credential fields.
  - Writes the role and a non-secret audit event in the same transaction. The final active Super Admin cannot be demoted; competing global role changes serialize through a PostgreSQL transaction advisory lock. Successful role changes publish a cross-worker `user.privilege_changed` event to close affected WebSocket connections. REST authorization and WebSocket reconnection reload role/state from PostgreSQL.
- `PATCH /api/v1/super-admin/users/{user_id}/status` accepts `{ "is_active": true|false }`, requires recent authentication, writes a non-secret audit event transactionally, and publishes the existing cross-worker privilege-change event. Deactivating the final active Super Admin conflicts; role changes and account status changes share the same PostgreSQL advisory lock.
- `GET /api/v1/super-admin/audit?page=1&size=50`
  - Allowed: `SUPER_ADMIN` only. Read-only, newest-first pagination (size 1–100). No API mutation or deletion route exists for audit records.
- First-account bootstrap is an operator-run `backend/scripts/bootstrap_super_admin.py` command. It requires the one-time `SQMS_ALLOW_SUPER_ADMIN_BOOTSTRAP=true` environment opt-in, interactive password entry for a new account, typed confirmation, and zero existing active Super Admin accounts. It serializes with role changes and stores an audit record. Never pass the password in command arguments or logs.

### Super Admin canteen administrator assignment (Milestone 10.5)

- `GET /api/v1/super-admin/canteens/{canteen_id}/administrators?page=1&size=50` lists only canteen-wide `MANAGER` assignments for global `CANTEEN_ADMIN` accounts. The response contains assignment/canteen/user IDs, name, email, account and assignment status, and timestamps.
- `POST /api/v1/super-admin/canteens/{canteen_id}/administrators` accepts `{ "user_id": 123 }`. It requires a Super Admin access token issued within the previous 300 seconds and accepts only an active global `CANTEEN_ADMIN` account.
- `PATCH /api/v1/super-admin/canteens/{canteen_id}/administrators/{assignment_id}` accepts `{ "is_active": true|false }`, is scoped to that canteen's canteen-wide `MANAGER` assignment, and also requires recent authentication. Reactivation requires the assigned account to remain active and have global role `CANTEEN_ADMIN`.
- The dedicated routes call the existing staff-assignment service. Create/reactivation/revocation audit events are written with the assignment mutation. Revocation uses the existing `assignment.revoked` Redis Pub/Sub event; recipients revalidate database-backed scope. The shared `/canteens/{canteen_id}/staff` create/update routes also require recent authentication when the actor is `SUPER_ADMIN`, so the general routes cannot bypass the sensitive-operation requirement. Assigned CANTEEN_ADMIN Manager operations retain existing behavior.

Limited HTTP requests return **429** with `Retry-After`. If Redis enforcement is unavailable, applicable HTTP requests fail closed with **503** and `Retry-After: 5`; the WebSocket application requests a **1013** close before acceptance, which the current ASGI transport exposes as an HTTP 403 handshake refusal. Client identity uses one application resolver, and deployments run Uvicorn with proxy-header handling disabled. `direct` and `render_conservative` modes ignore forwarded client-IP headers; `trusted_cidrs` mode accepts X-Forwarded-For only when the direct peer matches a valid, explicitly configured non-catch-all `TRUSTED_PROXY_IPS` network. Malformed or duplicate X-Forwarded-For fields fall back to the peer address. Render currently uses `render_conservative` because no authoritative ingress peer CIDR allowlist is published; rate limits therefore use the Render socket peer, which can be shared by multiple visitors and may create quota contention. Redis keys contain hashed identity components. Repeating an order request with the same authenticated user and idempotency key does not consume an additional order slot; normal idempotency fingerprint and ownership checks still apply. Rate-limit defaults are initial policy values and have not been capacity-certified against measured peak traffic.

### OpenAPI route inventory
This inventory is checked against `app.openapi()` from `backend/app/main.py`. Path parameters are shown in braces; list query parameters and bodies are described above.

| Method | Path | Operation |
|---|---|---|
| POST | `/api/v1/auth/login` | OAuth2 password login |
| POST | `/api/v1/auth/register` | Customer registration |
| GET | `/api/v1/auth/me` | Current user |
| GET, POST | `/api/v1/canteens` | List / create canteens |
| GET, PATCH | `/api/v1/canteens/{canteen_id}` | Read / update canteen |
| GET, POST | `/api/v1/canteens/{canteen_id}/categories` | List / create categories |
| GET, PATCH | `/api/v1/canteens/{canteen_id}/categories/{category_id}` | Read / update category |
| GET, POST | `/api/v1/canteens/{canteen_id}/counters` | List / create counters |
| GET, PATCH | `/api/v1/canteens/{canteen_id}/counters/{counter_id}` | Read / update counter |
| GET | `/api/v1/canteens/{canteen_id}/counters/{counter_id}/queue` | Counter queue status |
| GET, POST | `/api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions` | List / start sessions |
| GET | `/api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/active` | Active session |
| GET | `/api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}` | Session detail |
| PATCH | `/api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/close` | Close session |
| GET, POST | `/api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/orders` | List / create orders |
| GET | `/api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/orders/{order_id}` | Staff order detail |
| PATCH | `/api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/orders/{order_id}/status` | Staff order status |
| POST | `/api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/serve-next` | Advance serving token |
| GET, POST | `/api/v1/canteens/{canteen_id}/items` | Browse / create menu items |
| GET, PATCH | `/api/v1/canteens/{canteen_id}/items/{item_id}` | Read / update menu item |
| GET, POST | `/api/v1/canteens/{canteen_id}/staff` | List / assign staff |
| GET | `/api/v1/canteens/{canteen_id}/staff/candidates` | Candidate lookup (`email` query) |
| GET | `/api/v1/canteens/{canteen_id}/staff/me` | Current user's assignments |
| GET, PATCH | `/api/v1/canteens/{canteen_id}/staff/{assignment_id}` | Read / update assignment |
| GET | `/api/v1/orders/me` | Customer order history |
| GET | `/api/v1/orders/{order_id}` | Customer order detail |
| POST | `/api/v1/orders/{order_id}/cancel` | Cancel customer order |
| GET | `/api/v1/super-admin/dashboard` | Super Admin aggregate dashboard |
| GET | `/api/v1/super-admin/users` | Paginated global user directory |
| POST | `/api/v1/super-admin/users` | Reauthenticated global account creation |
| PATCH | `/api/v1/super-admin/users/{user_id}/role` | Reauthenticated global role change |
| PATCH | `/api/v1/super-admin/users/{user_id}/status` | Reauthenticated account activation/deactivation |
| GET | `/api/v1/super-admin/audit` | Read-only privileged audit listing |
| GET, POST | `/api/v1/super-admin/canteens/{canteen_id}/administrators` | List / assign canteen administrators |
| PATCH | `/api/v1/super-admin/canteens/{canteen_id}/administrators/{assignment_id}` | Revoke / restore canteen administrator assignment |
| POST | `/api/v1/ws/ticket` | Issue WebSocket ticket |
| GET | `/` | API welcome |
| GET | `/health` | Process health |
| GET | `/health/live` | Process liveness |
| GET | `/health/db` | Database health |
| GET | `/health/ready` | Dependency readiness |
| GET | `/metrics` | Internal Prometheus exposition; disabled by default |

The WebSocket routes `/ws` and `/api/v1/ws` are ASGI WebSocket routes and therefore do not appear as HTTP methods in the OpenAPI inventory.

#### Order response fields (source of truth: `backend/app/schemas/order.py`)

- `OrderResponse`: `id`, `user_id`, `order_number`, `session_id`, `token_number`, `status`, `total_amount`, `special_instructions`, `placed_at`, `ready_at`, `completed_at`, `cancelled_at`, `cancellation_reason`, `items`, `is_replayed`, `created_at`, `updated_at`.
- Each `items[]` element is `OrderItemResponse`: `id`, `order_id`, `menu_item_id`, `item_name_snapshot`, `unit_price`, `quantity`, `subtotal`, `notes`, `created_at`, `updated_at`.
- Monetary values are Decimal values serialized as JSON decimal strings. The display layer must use `unit_price` and `subtotal`; `unit_price_snapshot` and `subtotal_price_snapshot` are not API response fields.

---

## 6. Frontend Route Hierarchy

- **Customer Routes**:
  - `/customer` -> Canteen Discovery
  - `/customer/canteens/:canteenId` -> Canteen Counters
  - `/customer/canteens/:canteenId/counters/:counterId/menu` -> Counter Menu
  - `/customer/canteens/:canteenId/counters/:counterId/menu/items/:itemId` -> Menu Item Detail
  - `/customer/cart` -> Cart Review & Revalidation
  - `/customer/orders/:orderId/confirmation` -> Order Confirmation
  - `/customer/orders/:orderId` -> Live Order Tracking
  - `/customer/orders` -> Order History
- **Staff Routes**:
  - `/staff/queue` -> Live Counter Queue & Order Fulfillment
  - `/staff/orders` -> Staff order management; `/staff/history` is not a registered route.
- **Admin Routes**:
  - `/admin` -> Redirects to active canteen overview
  - `/admin/canteens/:canteenId/overview` -> Overview Metrics
  - `/admin/canteens/:canteenId/counters` -> Counter Management
  - `/admin/canteens/:canteenId/staff` -> Staff Assignment Management
  - `/admin/canteens/:canteenId/categories` -> Category Management
  - `/admin/canteens/:canteenId/menu` -> Menu Item Management
  - `/admin/canteens/:canteenId/sessions` -> Service Session Management
