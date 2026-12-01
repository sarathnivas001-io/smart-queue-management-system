# Milestone 10.4 — Secure Global Role Provisioning and Audit Foundation

**Status:** Backend implementation and targeted checks complete. Live migration/API, Redis multi-worker invalidation, and browser acceptance remain for the isolated Stage 10.7 integration checkpoint.
**Authorization:** User-approved Milestone 10 scope, 2026-12-01.
**Base checkpoint:** `a9af704` (Stage 10.3 canteen management).

## Delivered

- Added `PATCH /api/v1/super-admin/users/{user_id}/role`, restricted to an active database-authorized Super Admin with an access token issued within the last 300 seconds. Extra request fields are rejected; the response schema omits phone, credentials, hashes and tokens.
- Role updates recheck the actor's current database role under lock, serialize all Super Admin population changes with a PostgreSQL transaction advisory lock, row-lock the target, and reject demotion of the final active Super Admin. Role and audit row commit together.
- Added the `audit_logs` model and Alembic migration. A read-only paginated `GET /api/v1/super-admin/audit` is available only to Super Admins; no ordinary application API updates or deletes audit rows. Audit details contain role values, not secrets.
- Added explicit, one-time CLI bootstrap. It requires `SQMS_ALLOW_SUPER_ADMIN_BOOTSTRAP=true`, refuses when an active Super Admin already exists, uses interactive password entry for a new account, requires typed confirmation, shares the role-governance lock, and records the operator action.
- Role changes publish the existing shared Redis event mechanism using `user.privilege_changed`; local and subscribed workers close affected sockets. REST requests reload roles from PostgreSQL and WebSocket reconnects revalidate account state.
- Updated the API contract and removed G19 from the development stage gate list; G19 remains deferred to production release.

## Verification

- `backend/venv/Scripts/python.exe backend/test_super_admin_role_governance.py`: exit 0; 6 assertions passed for transactional audit, advisory lock, final-admin protection, five-minute reauthentication, mass-assignment/response minimization, socket invalidation, and bootstrap safeguards.
- Python compilation passed for the model, migration, router, service, tests and bootstrap script.
- OpenAPI inspection: 35 path templates, including role mutation and read-only audit listing.
- Alembic offline `upgrade head --sql` rendered the complete migration chain through `4e2d91b6a701` successfully; no database was contacted or modified.
- `git diff --check` passed.
- Live migration application, role-governance concurrency against PostgreSQL, multi-worker socket invalidation and browser mutation acceptance were not run at this checkpoint.

## Limits and next checkpoint

The audit table is append-only through application routes, and the migration has only been rendered offline. Bootstrap was not executed. Redis behavior is covered locally in-process; live cross-worker confirmation remains scheduled with the existing isolated infrastructure harness during final integration. No existing development or QA database was changed. Next implementation stage: 10.5, controlled canteen administrator assignments.
