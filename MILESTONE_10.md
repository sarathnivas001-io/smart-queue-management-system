# Milestone 10 — Super Admin Portal Specification (Draft)

**Planning only. No feature work is authorized here.** A protected route/layout and static placeholder already exist. Obtain explicit user approval before implementing each stage. Requirements marked “Needs approval” must be decided first.

## Verified prerequisite checkpoint (2026-11-30)

The isolated default regression passed 45/45 suites (1,196 checks), and the frontend production build passed. This does not close all prerequisites: browser Gate 11 is partial and revealed an order confirmation amount display defect; live Redis multi-process Gate 16 is blocked because Redis/Docker are unavailable. API contract reconciliation and production/security policy checks remain open. Milestone 10 feature work is not eligible until the outstanding mandatory gates close and a specific stage is approved. See PRE_MILESTONE_10_REPORT.md and VERIFICATION_GATES.md for evidence.

## Shared constraints and decisions

- Preserve React/Vite JavaScript/JSX, FastAPI/Python, PostgreSQL, async SQLAlchemy/Alembic, existing auth and RBAC.
- Backend authorization remains authoritative. Scope every identifier; deny by default; protect SUPER_ADMIN roles/accounts; audit privileged mutations.
- Reuse existing services, routes, contexts, pagination, layout, Redis and WebSocket paths. Avoid new dependencies and API/schema changes without approval.
- Preserve order/session history. Prefer lifecycle/deactivation actions over hard deletion where appropriate.
- Use isolated DB/services for integration, concurrency and browser verification.
- Decisions needed: supported global operations; who can grant SUPER_ADMIN; global user edit/deactivation policy; audit retention/export; metrics and definitions; visible PII; destructive-action confirmation.

## Stage 10.1 — Architecture and backend audit

- **Objectives:** map current Super Admin routes, permissions, endpoints and gaps; compare source/contracts/schema.
- **Functional/backend/API:** capability and route inventory; propose missing endpoint/contracts only. No behavior change in this audit.
- **Frontend:** map current shell/reusable pages and loading, empty, error states.
- **Security:** prove global permission paths and scoping; list risks without changing them.
- **Edge cases:** empty/inactive resources, partial API failures, large lists, stale permissions.
- **Acceptance/tests/gates:** source-backed capability matrix, endpoint/security matrix, migration/dependency impact and reviewed plan; contract/RBAC gates recorded; no source edits.
- **Completion:** user-reviewed audit and approved product/API scope.
- **Needs approval:** global user/role scope and audit requirements.

## Stage 10.2 — Global dashboard

- **Objectives:** replace static shell with a real data-backed overview.
- **Requirements:** approved global counts/status and links, server-defined filters/freshness, loading/empty/error states and accessible responsive layout.
- **Backend/API:** reuse existing list APIs when accurate; add server aggregates only if necessary, documented and approved.
- **Security/edge cases:** SUPER_ADMIN-only endpoints; no PII leakage; handle zero resources, inactive records, partial failures, changing data.
- **Acceptance/tests:** reconcile displayed metrics to source data; role denial, pagination/aggregation tests and browser viewports.
- **Gates/completion:** relevant G03/G11/G12/G17 pass; docs updated; stage report approved.
- **Needs approval:** metrics, date windows, privacy fields, refresh behavior.

## Stage 10.3 — Canteen management

- **Objectives:** global review and approved canteen operations.
- **Requirements:** paginated/searchable list, detail, create/update/lifecycle actions only as approved; preserve counters, menus, sessions and orders.
- **Backend/API:** verify current endpoints; add only scoped, contract-documented operations if needed.
- **Frontend:** list/detail/forms, validation, duplicate-submit protection, conflict/loading/empty/error states.
- **Security/edge cases:** SUPER_ADMIN enforcement, IDs validated, no unintended cascade/hard deletion; duplicate names, active sessions/orders, concurrent changes, empty pages.
- **Acceptance/tests:** positive/negative RBAC, constraints, concurrency, lifecycle and browser workflows.
- **Gates/completion:** G02/G03/G06/G11/G17 pass; migration review if applicable; docs updated.
- **Needs approval:** lifecycle actions and active-session/order impact on deactivation.

## Stage 10.4 — Secure global role provisioning

- **Objectives:** approved, auditable global role assignment.
- **Requirements/API:** eligible-user lookup, explicit role mutation, constrained schema and atomic update; prevent escalation chains, invalid states, races, mass assignment.
- **Frontend:** show current role/state, authorized controls, confirmation, denial/conflict feedback.
- **Security:** decide SUPER_ADMIN grant/bootstrap policy; audit actor/target/old/new/time/reason; consider reauthentication/MFA; decide last-admin and self-demotion protection.
- **Edge cases:** concurrent changes, inactive target, self-target, last privileged account, historical/active assignments.
- **Acceptance/tests:** privilege matrix, atomicity/concurrency, audit records, API schemas and browser security acceptance.
- **Gates/completion:** G02/G03/G08/G11/G17/G19 and security review pass.
- **Needs approval:** grant matrix, bootstrap, last-admin, reauthentication and audit rules.

## Stage 10.5 — Canteen administrator assignment

- **Objectives:** manage approved CANTEEN_ADMIN access without breaking staff assignment rules.
- **Requirements/API:** eligible account discovery, assign/reassign/deactivate/reactivate per approved lifecycle; preserve MANAGER protections and unique active assignments.
- **Frontend:** canteen-scoped workflow with current state and conflicts.
- **Security/edge cases:** role/active checks; duplicate assignment, concurrent reassignment, last admin, active sessions/orders.
- **Acceptance/tests:** lifecycle, isolation, concurrency, role matrix and browser workflow.
- **Gates/completion:** G02/G03/G06/G08/G11/G17 pass.
- **Needs approval:** eligible roles, multiplicity and last-admin protection.

## Stage 10.6 — Global user and resource management

- **Objectives:** deliver only approved search, view and lifecycle operations.
- **Requirements/API:** paginated search/filter, minimal fields, stable ordering, constrained filters, audit sensitive changes; soft deactivation if approved.
- **Frontend:** accessible lists/detail, PII minimization, loading/empty/error, impact confirmation.
- **Security/edge cases:** SUPER_ADMIN checks on each endpoint, BOLA/mass assignment defense, protect historical references; large lists, inactive/deactivated targets, concurrent updates.
- **Acceptance/tests:** API scope/contract, pagination, minimization, lifecycle integrity and browser tests.
- **Gates/completion:** G02/G03/G11/G12/G17/G19 pass; operator docs complete.
- **Needs approval:** exact resources/actions, visible fields and retention/soft-delete policy.

## Stage 10.7 — Integration and security verification

- **Objectives:** verify complete approved portal; close scoped defects.
- **Requirements:** isolated full regression, production build, API contract, migrations, browser, RBAC, concurrency and Redis/WebSocket checks where used.
- **Security:** privilege escalation, object authorization, XSS/secret exposure, rate limits, audit, stale socket permissions and abuse paths.
- **Acceptance:** approved criteria pass; no untriaged critical/high issue; residual blocked gates are explicit and accepted before closure.
- **Gates/completion:** reconcile register with exact commands/environment/evidence; update progress/changelog/report; obtain closure approval before advancing.
- **Needs approval:** acceptance of residual risk or unavailable live verification.
