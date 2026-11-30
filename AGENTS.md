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
5. Run applicable regression checks after every implementation stage, in an isolated test environment. If a suite targets a development database or cannot be isolated, stop and report the blocker rather than running it unsafely.
6. Do not bypass verification gates. A PASS requires evidence meeting the criteria. Distinguish static inspection, automated testing, browser acceptance, and live infrastructure verification.
7. Update docs and progress with verified behavior and exact check results. Report blockers, errors, skipped checks, risks, pending requirements, and the next approval needed.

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

- Consolidated regression: python backend/run_all_tests.py (48 standard suites: 44 backend scripts and 4 frontend utility/contract suites; optional infrastructure suite is separate).
- Original subset: python backend/run_all_tests.py --original-only.
- Optional Redis/multi-worker integration: python backend/run_all_tests.py --include-infra. It verifies two Uvicorn processes, Pub/Sub delivery, recipient isolation and ticket replay. It requires a `sqms_test_*` database plus loopback Redis on a dedicated non-default port and logical DB; it refuses to drop schemas or use the default persistent Redis port.
- Frontend utility: node frontend/test_pagination_utils.mjs.
- Frontend contract regressions: node frontend/test_order_item_amounts.mjs, node frontend/test_admin_menu_management_contract.mjs, and node frontend/test_order_tracking_session_lookup.mjs.
- Frontend build: from frontend/, npm run build. Vite currently warns that the JS chunk exceeds 500 kB; record it. Use safe output when preserving existing generated files.
- No frontend test or lint script is defined in package.json. Do not report either as run.
- Backend tests are custom executable suites, not a pytest-discovered suite. Several read DATABASE_URL; inspect setup/cleanup and target before execution. A test name does not establish safety.

Record exact commands, exit codes, counts, failures, warnings, skips, environment limits, and cleanup. Historical results must be sourced and labeled historical. Never overwrite/discard user work, reset, or push. Initialize Git only with explicit approval; the local baseline was authorized on 2026-11-30. Do not create a remote without separate approval. Report blockers and pending requirements with impact and what is needed next.
