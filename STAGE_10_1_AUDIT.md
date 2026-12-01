# Milestone 10.1 — Super Admin Architecture and Backend Audit

**Status:** Draft for user review. Source inspection only; no application source, API behavior, schema, or dependencies were changed.
**Checkpoint:** `6448c73` (`Record browser acceptance and approve G15 disposition`)
**Scope:** Stage 10.1 of `MILESTONE_10.md`; no Stage 10.2+ work has started.

## Findings

### Current portal and reusable frontend

- `frontend/src/App.jsx:141-152` mounts `/super-admin` behind `ProtectedRoute` with `SUPER_ADMIN`. The `canteens`, `users`, and wildcard child routes all render `SuperAdminHome`.
- `frontend/src/pages/super-admin/SuperAdminHome.jsx:4-31` is static card content; it has no API calls, data states, or mutation behavior. Its role-governance and platform-health descriptions therefore do not represent completed portal features.
- `frontend/src/layouts/SuperAdminLayout.jsx:26-32,59-70` provides the shell and “All Canteens” / “Global Users” navigation. There are no matching Super Admin list/detail pages or dedicated service modules.
- Existing reusable pieces include the shared API client, `canteenService`, menu/staff/session services and the canteen admin layout/context. `CanteenOverview` demonstrates loading, error, empty, partial-data and refresh handling. Its dashboard summary currently composes per-canteen API calls in the client; it is not a global aggregate.
- `frontend/src/pages/HealthCheck.jsx` and `frontend/src/services/healthService.js` check `/health` and `/health/db` (API process and PostgreSQL). They do not provide Redis health telemetry, despite the Super Admin placeholder card copy.

### Existing backend capabilities and authorization

| Capability | Existing API | Super Admin enforcement and current gap |
|---|---|---|
| Authentication/profile | `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me` | Registration fixes the new account role to `CUSTOMER`; `/me` returns only the authenticated profile. There is no global user list/detail, role-change, or user-lifecycle endpoint. |
| Canteens | `GET/POST /api/v1/canteens`, `GET/PATCH /api/v1/canteens/{canteen_id}` | List is paginated and returns all canteens to Super Admin; create is Super Admin-only; details permit Super Admin; update permits Super Admin or an assigned canteen-wide Manager. No hard-delete route exists. The frontend service lacks a `createCanteen` wrapper. |
| Counters | `GET/POST /api/v1/canteens/{canteen_id}/counters`, `GET/PATCH .../{counter_id}` | Super Admin is allowed through the same scope dependency, which verifies that the counter belongs to the requested canteen. Counter lifecycle uses `is_active`; no hard-delete route exists. |
| Categories/menu | Nested `GET/POST/PATCH` categories and items under `/api/v1/canteens/{canteen_id}` | Super Admin and assigned canteen Managers may operate on them; cross-canteen scope is checked. Lifecycle is represented by active/availability fields; no hard-delete route exists. |
| Staff assignments | Nested `GET/POST/PATCH` `/staff` endpoints and candidate lookup | Super Admin can assign operational roles, including Manager. The service prevents assigning a Super Admin as canteen staff and restricts Manager assignment changes to Super Admin. This is not a global user-role provisioning API. |
| Sessions, queue, orders | Nested session, queue and order routes under canteen/counter/session paths | Existing scope dependency grants Super Admin cross-canteen access after validating resource relationships. These APIs support operational work; they do not provide system-wide dashboard aggregates or global user governance. |

The API contract at `docs/API_CONTRACT.md` describes `SUPER_ADMIN` as having “global provisioning privileges” (line 31), but the current authentication API has no global account/role provisioning routes. Existing Manager assignment capability is narrower. This contract wording should be clarified when product/API scope is approved.

The backend remains the authorization boundary: `get_current_user` loads current role and active state from PostgreSQL; `require_roles` checks that database-backed role; `require_canteen_staff` validates requested canteen/counter relationships and grants Super Admin cross-canteen access. Frontend `ProtectedRoute` is only a navigation guard.

## Capability and security gaps

1. **Global user access:** No paginated global user search/detail or lifecycle endpoint exists. `UserResponse` includes email, full name, phone, role, active state and creation time, so a future user directory needs explicit field-level PII approval and least-privilege response schemas.
2. **Global role provisioning:** No application API grants or revokes `SUPER_ADMIN`; public registration is customer-only. There is no documented bootstrap, grant matrix, last-admin protection, self-demotion, reauthentication/MFA, or recovery policy.
3. **Auditability:** No audit model/service or Alembic audit migration is present in the inspected backend model/service/migration paths. The proposed privileged-operation audit fields therefore require a storage and retention decision and likely a schema migration.
4. **Global metrics:** Existing per-canteen summaries aggregate multiple resource calls client-side. Metric definitions, date windows, freshness, large-installation behavior and partial-failure semantics need approval before adding global dashboard APIs.
5. **Lifecycle effects:** Existing canteen/counter/category/item operations generally update active/availability state, preserving history. Canteen deactivation behavior with active sessions/orders needs an explicit policy; physical deletion is constrained by foreign keys and is not an available API operation.
6. **Health claims:** The placeholder implies PostgreSQL and Redis telemetry, while the current health UI exposes API and PostgreSQL checks only. Define whether the Super Admin dashboard needs Redis state and what an operational health signal means before displaying it.

## Schema and dependency impact

- A read-only dashboard and existing canteen/counter operations can start from current models and APIs; no new frontend dependency is indicated. Preserve React/Vite/JSX and the existing service/client patterns.
- The current schema already represents user global role/active state, canteen/counter lifecycle, assignments and operational history. Global user CRUD/role changes need new API schemas/services; durable audit records are not present and would require a separately reviewed migration if approved.
- Global aggregate endpoints may be needed for bounded database work at scale, but should be selected only after metrics and freshness are defined. Avoid N+1 fan-out across all canteens as an assumed design.
- No dependency, migration, or architecture change is approved by this audit.

## Scope decisions for user review

Before approving implementation scope, decide:

1. **Dashboard:** Which global counts and status breakdowns are required? Define active/inactive semantics, date window, freshness, refresh behavior, and whether partial metric failures are acceptable. Confirm whether any user-level data is excluded from the dashboard.
2. **Canteen operations:** Which Super Admin actions are in scope: read/list, create, update, or deactivate? Confirm behavior when sessions, orders, counters or assignments exist. Preserve soft lifecycle and historical records unless separately approved.
3. **Global users and roles:** Which account types are searchable and which fields may be shown? Which role transitions are allowed? Who may create/grant/revoke `SUPER_ADMIN`, how is the first account bootstrapped, and what protects the last administrator and self-demotion?
4. **Audit:** Confirm whether role and lifecycle mutations must be durably audited; specify actor/target/old/new/time/reason, retention/export, access controls and recovery expectations.
5. **Security/session policy:** Confirm whether sensitive role mutations need reauthentication or MFA, and whether deactivation must revoke active access immediately (REST tokens and live sockets).

No choice is assumed by this report. Stage 10.2 (and later stages requiring these decisions) must wait for approval of its specific scope.

## Verification-gate note

The Stage 10.7 completion criteria in `MILESTONE_10.md` list G19 as a required pass. The approved project decision defers G19 target-specific checks to production release and keeps G19 blocked. These criteria conflict; resolve that conflict explicitly before Stage 10.7. This does not change G19's current blocked status or authorize production work.

## Stage 10.1 outcome

The source-backed capability, API/security, schema and dependency audit is prepared. No source edits or tests were needed for this read-only audit. **Stage 10.1 remains pending user review and approval of product/API scope.**
