# Milestone 10 — Super Admin Portal

**Status: Implementation authorized; Stage 10.7 verification is partial.** The user approved the product/API scope and sequential Stage 10.1–10.7 implementation on 2026-12-01. Stage 10.7 passed the full isolated regression and production build; new Super Admin browser acceptance and one additional live account-status WebSocket check remain unverified. Do not begin Milestone 11.

## Verified prerequisite checkpoint (2026-12-01)

Pre-Milestone 10 development prerequisites are satisfied or resolved by approved disposition. G04/G06/G11 browser acceptance was reported by the user as 26/26 passed; G15 is satisfied for development entry by the user's approved indeterminate-impact disposition while the underlying incident stays open and records remain preserved. G09/G10/G18 development evidence and the existing full regression, live Redis and production build evidence are retained in `VERIFICATION_GATES.md`. G19 target-specific deployment checks and workload-based rate-limit capacity validation remain deferred to production release; G19 stays BLOCKED and is not a Milestone 10 development completion criterion. Do not repeat completed evidence without a relevant change.

## Shared constraints and decisions

- Preserve React/Vite JavaScript/JSX, FastAPI/Python, PostgreSQL, async SQLAlchemy/Alembic, existing auth and RBAC.
- Backend authorization remains authoritative. Scope every identifier; deny by default; protect SUPER_ADMIN roles/accounts; audit privileged mutations.
- Reuse existing services, routes, contexts, pagination, layout, Redis and WebSocket paths. Avoid new dependencies and API/schema changes without approval.
- Preserve order/session history. Prefer lifecycle/deactivation actions over hard deletion where appropriate.
- Use isolated DB/services for integration, concurrency and browser verification.
- Approved decisions: global metrics and polling; no hard deletion; conflict-safe canteen deactivation; minimal global user fields; secure Super Admin bootstrap/grants and last-admin concurrency protection; auditable role/assignment/account/canteen mutations; sensitive-session invalidation. Details are in `DECISIONS.md`.

## Stage 10.1 — Architecture and backend audit

- **Objectives:** map current Super Admin routes, permissions, endpoints and gaps; compare source/contracts/schema.
- **Functional/backend/API:** capability and route inventory; propose missing endpoint/contracts only. No behavior change in this audit.
- **Frontend:** map current shell/reusable pages and loading, empty, error states.
- **Security:** prove global permission paths and scoping; list risks without changing them.
- **Edge cases:** empty/inactive resources, partial API failures, large lists, stale permissions.
- **Acceptance/tests/gates:** source-backed capability matrix, endpoint/security matrix, migration/dependency impact and reviewed plan; contract/RBAC gates recorded; no source edits.
- **Completion:** source-backed audit reviewed; user approved scope on 2026-12-01. Complete and committed in `2d50bf3` with the audit update in `STAGE_10_1_AUDIT.md`.

## Stage 10.2 — Global dashboard

- **Objectives:** replace static shell with a real data-backed overview.
- **Requirements:** approved global counts/status and links, server-defined filters/freshness, loading/empty/error states and accessible responsive layout.
- **Backend/API:** reuse existing list APIs when accurate; add server aggregates only if necessary, documented and approved.
- **Security/edge cases:** SUPER_ADMIN-only endpoints; no PII leakage; handle zero resources, inactive records, partial failures, changing data.
- **Acceptance/tests:** reconcile displayed metrics to source data; role denial, pagination/aggregation tests and browser viewports.
- **Gates/completion:** relevant G03/G11/G12/G17 pass; docs updated; stage report approved.
- **Approved scope:** global metrics, order value labeled as not payments, authoritative queries, manual refresh and configurable polling.

## Stage 10.3 — Canteen management

- **Objectives:** global review and approved canteen operations.
- **Requirements:** paginated/searchable list, detail, create/update/lifecycle actions only as approved; preserve counters, menus, sessions and orders.
- **Backend/API:** verify current endpoints; add only scoped, contract-documented operations if needed.
- **Frontend:** list/detail/forms, validation, duplicate-submit protection, conflict/loading/empty/error states.
- **Security/edge cases:** SUPER_ADMIN enforcement, IDs validated, no unintended cascade/hard deletion; duplicate names, active sessions/orders, concurrent changes, empty pages.
- **Acceptance/tests:** positive/negative RBAC, constraints, concurrency, lifecycle and browser workflows.
- **Gates/completion:** G02/G03/G06/G11/G17 pass; migration review if applicable; docs updated.
- **Approved scope:** no permanent deletion; deactivation returns conflict while active sessions or outstanding orders exist and preserves related records.

## Stage 10.4 — Secure global role provisioning

- **Objectives:** approved, auditable global role assignment.
- **Requirements/API:** eligible-user lookup, explicit role mutation, constrained schema and atomic update; prevent escalation chains, invalid states, races, mass assignment.
- **Frontend:** show current role/state, authorized controls, confirmation, denial/conflict feedback.
- **Security:** implement the approved bootstrap/grant policy, audit actor/target/old/new/time/outcome, recent-authentication requirement and concurrent final-active-admin protection.
- **Edge cases:** concurrent changes, inactive target, self-target, last privileged account, historical/active assignments.
- **Acceptance/tests:** privilege matrix, atomicity/concurrency, audit records, API schemas and browser security acceptance.
- **Gates/completion:** G02/G03/G08/G11/G17 and security review pass. G19 target-specific checks are deferred to production release and remain blocked.
- **Approved scope:** secure bootstrap, privileged grants, recent authentication, final-active-admin concurrency protection and non-secret audit data.

## Stage 10.5 — Canteen administrator assignment

- **Objectives:** manage approved CANTEEN_ADMIN access without breaking staff assignment rules.
- **Requirements/API:** eligible account discovery, assign/reassign/deactivate/reactivate per approved lifecycle; preserve MANAGER protections and unique active assignments.
- **Frontend:** canteen-scoped workflow with current state and conflicts.
- **Security/edge cases:** role/active checks; duplicate assignment, concurrent reassignment, last admin, active sessions/orders.
- **Acceptance/tests:** lifecycle, isolation, concurrency, role matrix and browser workflow.
- **Gates/completion:** G02/G03/G06/G08/G11/G17 pass.
- **Approved scope:** controlled assignment and revocation, current permission checks and existing cross-worker revocation support.

## Stage 10.6 — Global user and resource management

- **Objectives:** deliver only approved search, view and lifecycle operations.
- **Requirements/API:** paginated search/filter, minimal fields, stable ordering, constrained filters, audit sensitive changes; soft deactivation if approved.
- **Frontend:** accessible lists/detail, PII minimization, loading/empty/error, impact confirmation.
- **Security/edge cases:** SUPER_ADMIN checks on each endpoint, BOLA/mass assignment defense, protect historical references; large lists, inactive/deactivated targets, concurrent updates.
- **Acceptance/tests:** API scope/contract, pagination, minimization, lifecycle integrity and browser tests.
- **Gates/completion:** G02/G03/G11/G12/G17 pass; operator docs complete. G19 target checks are deferred to production release and remain blocked.
- **Approved scope:** paginated/searchable user management with minimal fields, account status controls, no impersonation, and no deletion of history.

## Stage 10.7 — Integration and security verification

- **Objectives:** verify complete approved portal; close scoped defects.
- **Requirements:** isolated full regression, production build, API contract, migrations, browser, RBAC, concurrency and Redis/WebSocket checks where used.
- **Security:** privilege escalation, object authorization, XSS/secret exposure, rate limits, audit, stale socket permissions and abuse paths.
- **Acceptance:** approved criteria pass; no untriaged critical/high issue; residual blocked gates are explicit and accepted before closure.
- **Gates/completion:** reconcile register with exact commands/environment/evidence; update progress/changelog/report. G19 target-specific checks and workload-based capacity validation are deferred to production release and remain BLOCKED; they do not block Milestone 10 development closure. Do not claim them passed. No Stage 11 work is authorized.
