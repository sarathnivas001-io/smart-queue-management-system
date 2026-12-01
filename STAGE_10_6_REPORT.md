# Stage 10.6 — Global user and resource management

**Date:** 2026-12-01  
**Status:** Implemented; targeted checks passed; live and browser acceptance remain for Stage 10.7.

## Scope delivered

- Added a Super Admin-only global user directory with stable ID ordering, pagination, name/email search, global role filter and active-status filter.
- Limited user responses to ID, email, name, existing global role, active status and account creation time. Password hashes, credentials, tokens, phone numbers and other unnecessary fields are not returned.
- Added recent-authenticated role and account-status mutations. Both use the existing PostgreSQL governance advisory lock and fresh actor/target row locks. The final active Super Admin cannot be demoted or deactivated under concurrent role/status changes.
- Role and status changes write non-secret audit events transactionally and publish the existing `user.privilege_changed` event to invalidate affected sockets. Inactive accounts remain preserved; no account deletion or impersonation path exists.
- Added the Super Admin user-management page with role/status/search filters, pagination, per-user role/status actions, confirmation prompts and accessible error/success feedback.
- Reconciled `docs/API_CONTRACT.md` and the OpenAPI inventory.

## Verification

- `backend/venv/Scripts/python.exe -m py_compile ...`: passed for the changed backend modules and test.
- `backend/venv/Scripts/python.exe backend/test_super_admin_global_users.py`: 3 checks passed for filtered query construction and field minimization, audited account-status mutation with socket invalidation, and rejection of final Super Admin deactivation.
- `node frontend/test_super_admin_user_management_contract.mjs`: passed.
- `app.openapi()` inspection: 39 HTTP path templates; API contract updated to match.
- `git diff --check`: passed (Git emitted only configured LF-to-CRLF notices for edited text files).

## Pending acceptance

- Browser acceptance was not run because native browser control is unavailable. Check the isolated Super Admin user directory, role and status mutations, confirmations, pagination, authorization and error cases in Stage 10.7 if browser control is available.
- Live PostgreSQL transaction/concurrency/audit checks and Redis/WebSocket session invalidation remain for Stage 10.7. No development or QA database was accessed or modified for this stage.
- No full regression or production build was repeated at this checkpoint.
