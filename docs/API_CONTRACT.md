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
  - Query: `page`, `size`.
  - Customer: Returns only active canteens. Admin: Returns all managed canteens.
- `GET /api/v1/canteens/{canteen_id}`
  - Returns: Canteen details.
- `PATCH /api/v1/canteens/{canteen_id}`
  - Allowed: `SUPER_ADMIN`, `CANTEEN_ADMIN` (canteen-wide Manager).
  - Body: `{ name?, location?, opening_time?, closing_time?, is_active? }`.
- `GET /api/v1/canteens/{canteen_id}/counters`
  - Returns: Paginated list of counters.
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
  - Allowed: `SUPER_ADMIN`, `CANTEEN_ADMIN` (canteen-wide Manager).
  - Excludes: Inactive users, `CUSTOMER` users, and `SUPER_ADMIN` users.
- `POST /api/v1/canteens/{canteen_id}/staff`
  - Allowed: `SUPER_ADMIN` (all roles), `CANTEEN_ADMIN` (`OPERATOR` and `CASHIER` only).
  - Body: `{ user_id, counter_id, staff_role }`.
- `PATCH /api/v1/canteens/{canteen_id}/staff/{assignment_id}`
  - Allowed: `SUPER_ADMIN` (all modifications), `CANTEEN_ADMIN` (non-manager modifications).

### Categories & Menu Items
- `GET /api/v1/canteens/{canteen_id}/categories`
  - Returns: List of categories.
- `POST /api/v1/canteens/{canteen_id}/categories`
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

### Service Sessions & Queue
- `POST /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions`
  - Allowed: `SUPER_ADMIN`, `CANTEEN_ADMIN` (Manager).
  - Body: `{ session_name }`.
- `GET /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/active`
  - Returns: Current active session or HTTP 404.
- `PATCH /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/close`
  - Allowed: `SUPER_ADMIN`, `CANTEEN_ADMIN` (Manager).
  - Pre-condition: All orders in session must be in terminal status (`COMPLETED`, `CANCELLED`). If unfinished orders exist, returns **HTTP 409 Conflict**.
- `GET /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/queue`
  - Allowed: Assigned staff (`MANAGER`, `OPERATOR`, `CASHIER`).
- `POST /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/serve-next`
  - Allowed: Assigned staff (`MANAGER`, `OPERATOR`). CASHIER receives HTTP 403.
  - Body: `{ expected_current_token: int }`.

### Customer Orders
- `POST /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/orders`
  - Allowed: Any active authenticated user.
  - Headers: `Idempotency-Key: <uuid>` (or `X-Idempotency-Key`).
  - Body: `{ items: [{ menu_item_id: int, quantity: int, notes?: str }], special_instructions?: str }`.
  - Transactional Semantics: Validates canteen, counter, session, availability, and category; snapshots item names and prices; calculates authoritative total; allocates sequential daily token.
  - Idempotent Replay: Retrying with identical key and payload returns existing committed order (`is_replayed=True`, HTTP 200).
- `GET /api/v1/orders/{order_id}`
  - Customer can only view own orders. Staff can view orders for their assigned counter.
- `GET /api/v1/orders/me`
  - Returns calling customer's order history.
- `POST /api/v1/orders/{order_id}/cancel`
  - Customer can cancel own order if still `PENDING`.
- `PATCH /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/orders/{order_id}/status`
  - Allowed: Assigned `MANAGER` or `OPERATOR`.
  - Body: `{ status: "IN_PREPARATION" | "READY_FOR_PICKUP" | "COMPLETED" | "CANCELLED" }`.

---

## 6. Frontend Route Hierarchy

- **Customer Routes**:
  - `/` -> Canteen Discovery
  - `/canteens/:canteenId` -> Canteen Counters and Menu
  - `/cart` -> Cart Review & Revalidation
  - `/customer/orders/:orderId/confirmation` -> Order Confirmation
  - `/orders/:orderId` -> Live Order Tracking
  - `/orders` -> Order History
- **Staff Routes**:
  - `/staff/queue` -> Live Counter Queue & Order Fulfillment
  - `/staff/history` -> Past Sessions / Orders
- **Admin Routes**:
  - `/admin` -> Redirects to active canteen overview
  - `/admin/canteens/:canteenId/overview` -> Overview Metrics
  - `/admin/canteens/:canteenId/counters` -> Counter Management
  - `/admin/canteens/:canteenId/staff` -> Staff Assignment Management
  - `/admin/canteens/:canteenId/categories` -> Category Management
  - `/admin/canteens/:canteenId/menu` -> Menu Item Management
  - `/admin/canteens/:canteenId/sessions` -> Service Session Management
