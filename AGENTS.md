# SQMS Project Guidance

## Project context and constraints

- Continue the existing Smart Queue Management System (SQMS). Extend the current implementation; do not rebuild or unnecessarily restructure it.
- Preserve the established architecture: React/Vite/React Router frontend in frontend/; FastAPI/Python backend in backend/app/; PostgreSQL as the system of record; async SQLAlchemy and Alembic for persistence/migrations; Redis Pub/Sub and WebSockets for realtime events.
- Frontend code must use JavaScript and JSX (.js/.jsx). Do not add TypeScript, .ts/.tsx files, or TypeScript configuration. Backend remains Python; this frontend language rule is not an instruction to migrate the backend.
- Read docs/API_CONTRACT.md before API work. Verify contracts against backend routes and frontend calls; record discrepancies before changing behavior.
- Preserve existing behavior, API contracts, security controls, transactional guarantees, historical order/session data, and regression coverage. Make the smallest approved changes.
- Do not add dependencies, change schemas, alter authentication/authorization, or make architectural changes without stage approval. Obtain separate approval for destructive actions, migrations, material dependency changes, or architecture changes.
- Never expose credentials. .env files are private configuration; use .env.example for shareable examples. Keep generated build output and local databases out of source control.

## Security and data integrity

- Backend authorization is the security boundary. Frontend route guards are a usability layer and never replace backend RBAC or resource-scope checks.
- Preserve least privilege, database-backed user/role checks, canteen/counter assignment scope, and cross-canteen isolation.
- Keep PostgreSQL authoritative for application state. Do not treat Redis Pub/Sub as durable event storage or an authoritative data source.
- Preserve server-side price and availability validation, Decimal currency arithmetic, atomic token allocation, and the single transaction for token allocation plus order and item snapshot persistence.
- Preserve idempotency semantics, immutable historical item snapshots, order lifecycle constraints, safe session closure, and database integrity constraints.
- Reuse existing WebSocket and Redis infrastructure. Preserve ticket authentication, scope checks, event privacy, and REST reconciliation after reconnect. Document deployment-dependent fail-open behavior and verify production settings.
- Do not weaken security rules, remove assertions, suppress failures, hard-delete historical records, or run destructive checks against production or valuable development data.

## Milestone and stage workflow

1. Read this file and relevant project records; recover the last evidence-backed checkpoint.
2. Inspect affected implementation, callers, API contract, migrations, and tests. Record assumptions and verification dependencies.
3. Propose one milestone/stage at a time with scope, acceptance criteria, dependencies, risks, and gates. Obtain explicit user approval before implementing each stage. Approval for one stage does not approve later stages.
4. Implement only the approved scope. Preserve unrelated user changes and do not advance stages automatically.
5. After an implementation change, run relevant targeted regression checks in an isolated test environment. Run the full regression at milestone closure, after significant integration changes, or when explicitly required. If a suite cannot be isolated, stop and report the blocker rather than running it unsafely.
6. Do not bypass verification gates. A PASS requires evidence meeting the criteria. Distinguish static inspection, automated testing, browser acceptance, and live infrastructure verification.
7. Update docs and progress with verified behavior and exact check results. Report blockers, errors, skipped checks, risks, pending requirements, and the next approval needed.

## Efficient task execution

- Inspect only files relevant to the current task; do not repeatedly audit the entire codebase.
- Reuse verified project context, prior test evidence and unchanged documentation when still applicable. Re-read only the parts made relevant by new work or changed evidence.
- Run targeted tests after individual changes. Reserve the full regression suite for milestone closure, significant integration changes, or an explicit user request.
- Run browser tests when UI behavior changes or browser acceptance criteria require them. Run live Redis tests when distributed behavior changes or a gate requires fresh live evidence.
- Give test and verification commands bounded timeouts. For long commands, use finite polling intervals and report a timeout rather than waiting indefinitely. Never wait indefinitely on a persistent server; bound startup/health checks and stop only processes launched for the task.
- Avoid repeated retries after the same command failure. Diagnose once, make a safe alternative attempt when appropriate, then report recurring failures and their impact.
- Continue authorized independent work when another requirement is blocked; record what is blocked and what is needed.
- Keep implementation reports concise. Update project records at meaningful checkpoints with verified outcomes, blockers and pending requirements.
- These efficiency rules do not relax security, data isolation, regression, browser acceptance, distributed-runtime, approval, or other mandatory verification gates.

## Limited consolidated authorization: pre-Milestone 10 (2026-11-30)

The user explicitly authorized in the 2026-11-30 consolidated completion request the remaining documented pre-Milestone 10 remediation scope: G09 checkout consistency, G10 assignment revocation, G18 shared rate limiting, G06/G11 isolated browser acceptance, applicable G16 live verification, local G19 production-readiness controls/specification, and closure of other documented mandatory pre-M10 gates. This authorization waives a separate approval between stages only within that scope. Continue one stage at a time, with inspection, regression/security verification, documentation and local commits; do not begin Milestone 10 feature work.

This limited authorization does not permit destructive changes to existing user/development data, development or production migrations, system-wide installations/services/configuration, administrator-level OS changes, major architectural changes outside the approved scope, paid/external infrastructure, public deployment, remote Git operations, or material changes to approved business/security policies. Stop for separate approval when any such action is required. Normal stage approval requirements remain in force for future milestones and work outside this pre-M10 scope.
## Project records and recovery

- PROJECT_CONTEXT.md — verified architecture and feature/environment notes.
- ROADMAP.md — milestone history and known contradictions.
- PROGRESS.md — authoritative checkpoint and next task.
- DECISIONS.md — confirmed constraints and separately labeled proposals.
- VERIFICATION_GATES.md — acceptance criteria, evidence, and status.
- MILESTONE_10.md — draft specification, not authorization to implement.
- CHANGELOG.md — verified changes only.
- PRE_MILESTONE_10_REPORT.md — current audit/readiness handover.
- docs/API_CONTRACT.md — API/data reference; reconcile conflicts with source.

When records conflict, preserve the conflict and evidence; do not choose an unsupported historical claim. For a new session, read AGENTS.md, PROGRESS.md, VERIFICATION_GATES.md, PROJECT_CONTEXT.md, and the relevant stage/report, then inspect Git status if a repository exists.

## Tests and verification

- Consolidated regression: `python backend/run_all_tests.py` runs 54 standard suites (47 backend scripts and 7 frontend utility/contract suites); the real multi-worker infrastructure harness is optional and separate. Each suite has a 180-second timeout. Before running, set `DATABASE_URL` to a disposable `sqms_test_*` database and set `SQMS_TEST_API_BASE` to an explicitly selected credential-free loopback API on a non-default port. The runner refuses to fall back to `backend/.env`'s database unless it is test-named, or to a default API port.
- Original subset: python backend/run_all_tests.py --original-only.
- Optional Redis/multi-worker integration: `python backend/run_all_tests.py --include-infra`. It verifies two Uvicorn processes, Pub/Sub delivery, recipient isolation, ticket replay, and the added shared-limit/revocation live assertions. It requires a `sqms_test_*` database plus a deliberately launched loopback Redis-compatible service on a dedicated non-default port and logical DB; it refuses to drop schemas or use the default persistent Redis port. Do not report live assertions as passed when the service is unavailable.
- Frontend utility: node frontend/test_pagination_utils.mjs.
- Frontend contract regressions: `node frontend/test_order_item_amounts.mjs`, `node frontend/test_admin_menu_management_contract.mjs`, `node frontend/test_order_tracking_session_lookup.mjs`, `node frontend/test_order_price_confirmation.mjs`, and `node frontend/test_super_admin_dashboard_contract.mjs`, and `node frontend/test_super_admin_canteen_contract.mjs`.
- Frontend build: from frontend/, npm run build. Vite currently warns that the JS chunk exceeds 500 kB; record it. Use safe output when preserving existing generated files.
- No frontend test or lint script is defined in package.json. Do not report either as run.
- Backend tests are custom executable suites, not a pytest-discovered suite. Several read DATABASE_URL; inspect setup/cleanup and target before execution. A test name does not establish safety.

The 48-suite / 1,212-check full pass is a historical baseline and does not replace results from the current 50-suite runner. Record exact commands, exit codes, counts, failures, warnings, skips, environment limits, and cleanup. Historical results must be sourced and labeled historical. Never overwrite/discard user work, reset, or push. Initialize Git only with explicit approval; the local baseline was authorized on 2026-11-30. Do not create a remote without separate approval. Report blockers and pending requirements with impact and what is needed next.


## Milestone 10 authorization (2026-12-01)

The user approved the product/API scope and authorized sequential implementation of Milestone 10 Stages 10.1?10.7. This specific authorization waives routine intermediate stage approvals only within the scope in `MILESTONE_10.md`, `STAGE_10_1_AUDIT.md`, and `DECISIONS.md`. Continue with internal stage checkpoints, targeted verification, local commits, and full regression at significant integration/final closure. Do not begin Milestone 11.

G19 target-specific deployment verification and workload-based rate-limit capacity validation are deferred to production release; preserve G19 as BLOCKED and do not make these prerequisites for Milestone 10 development closure. Preserve the approved G15 indeterminate-impact disposition and all potentially affected records. The existing development-data, external-infrastructure, destructive-action, remote-Git, and secret-protection restrictions remain in force.
