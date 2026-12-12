# SQMS Portfolio Deployment Readiness

**Assessment date:** 2026-12-12
**Status (2026-12-12):** The owner reports an initial hosted portfolio deployment at [SQMS Web](https://sqms-web-g3lg.onrender.com) and [SQMS API](https://sqms-api-d752.onrender.com), using Neon PostgreSQL and Upstash Redis. Backend startup succeeded; `/health/ready` returned `status=ready`, `database=connected`, and `redis=connected`; Redis connection and Pub/Sub subscription succeeded; and eight hosted Customer registration/login/dashboard integration checks passed. Hosted demo-data initialization and full hosted application acceptance remain pending. This is not a production-readiness acceptance.
**Intent:** Public portfolio demonstration with synthetic data, not a live institutional or commercial canteen.

## 1. Hosting assessment

| Proposed component | Assessment from SQMS source | Conditions and limitations |
| --- | --- | --- |
| Render Static Site | **Initial deployment reported live** at [SQMS Web](https://sqms-web-g3lg.onrender.com). Vite produces static output in `frontend/dist`; React Router uses browser history. | Initial hosting does not itself verify deep-link refresh, full workflows, or production readiness. Keep the three `VITE_*` values public and free of secrets. |
| Render Web Service | **Initial hosted service deployment reported successful; full target acceptance pending.** FastAPI/Uvicorn can bind `0.0.0.0` and the platform `PORT`; the owner reports startup/readiness and eight hosted frontend integration checks. | The initial smoke is not the bounded proxy-security, load, backup/recovery, or full role-workflow acceptance. Keep one worker, `/health/ready`, and Uvicorn proxy headers disabled. In `render_conservative`, forwarded client identity is ignored and limits may be shared among visitors. |
| Neon PostgreSQL | **Direct and pooled connectivity, TLS smoke, migration initialization, and hosted readiness reported verified.** SQMS uses PostgreSQL, SQLAlchemy async, and `asyncpg`. | Use the pooled endpoint for runtime evaluation and the direct endpoint for controlled migrations and future guarded initialization. Smoke checks are not workload or production-capacity validation. The owner-reported hosted test has since registered one synthetic Customer, so the earlier post-migration empty-table snapshot is historical. |
| Upstash Redis | **Initial hosted connection and Pub/Sub subscription reported successful.** SQMS uses Redis TCP for `PING`, Lua `EVAL` rate limits, `SET ... NX EX` single-use tickets, and persistent Pub/Sub. | Use the native TLS Redis URL (`rediss://`), not REST. The initial startup smoke does not establish sustained Pub/Sub recovery, command quotas, or workload behavior. |
| GitHub | **Published to the owner's public repository.** The repository was reviewed and pushed to `https://github.com/sarathnivas001-io/smart-queue-management-system`. | Do not include local credentials, operational manifests, or unreviewed evidence in later commits. |

This records an initial hosted evaluation deployment, not complete application acceptance or a provider guarantee. The eight frontend checks are owner-reported and covered Customer registration, login, and dashboard loading only. Public provider limits can change; reconfirm them in provider dashboards before changing resources or plans.

## 2. Source-level compatibility details

### Frontend

- Build command: `npm ci && npm run build` (Vite build script uses `--configLoader runner`). Output: `frontend/dist/`.
- SPA fallback required: rewrite all unknown static paths (`/*`) to `/index.html`, so refreshes of `/customer/orders`, `/admin/...`, and other browser routes return the SPA entry point.
- Build-time public variables: `VITE_API_BASE_URL`, `VITE_BACKEND_BASE_URL`, and `VITE_WS_BASE_URL`. Production values need `https://` and `wss://` respectively. Vite embeds them in public client assets; never place keys or credentials in `VITE_*` variables.
- No Node server or persistent frontend filesystem is required at runtime.

### Backend

- Entrypoint: `app.main:app`; with Render root directory `backend`, build with `pip install -r requirements.txt` and start with `python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1 --no-proxy-headers`.
- The local backend virtual environment uses Python 3.11.9. For staging, set `PYTHON_VERSION=3.11.18`, the current upstream 3.11 security release; Render requires a fully qualified version and documents support for released versions. Python 3.11.18 is source-only, while SQMS has only been exercised locally on 3.11.9, so confirm Render can build that runtime and run the deployment smoke before accepting it. Render's current default is 3.14.10 for newly created services; do not rely on that moving default without a compatibility run.
- The current app's lifespan connects Redis, starts its listener, and closes Redis and database resources at shutdown. Alembic migrations are **not** run automatically by application startup. Apply migrations once, as a controlled release operation, against the intended synthetic demo database.
- Health routes include `/health`, `/health/live`, `/health/db`, and `/health/ready`. Readiness checks PostgreSQL and Redis when production or rate limiting requires Redis; a dependency failure returns 503.
- Uvicorn must listen on `0.0.0.0:$PORT` with `--no-proxy-headers`. Render sets Python `FORWARDED_ALLOW_IPS=*` by default; override it with `127.0.0.1,::1` and keep the explicit CLI flag. Application proxy modes are `direct` (local), `trusted_cidrs` (verified CIDRs only), and `render_conservative` (Render runtime markers plus configured HTTPS origin; ignores X-Forwarded-For and X-Forwarded-Proto). Render does not document fixed inbound proxy CIDRs, and its private network bypasses Cloudflare. The Render mode uses configured HTTPS/WSS scheme but the direct socket peer for rate-limit and metrics identity. Metrics must remain disabled in this mode.
- Production WebSocket Origin validation requires exactly one Origin matching `CORS_ALLOWED_ORIGINS`; missing and duplicate Origin values are rejected outside local development. Signed, single-use ticket authentication and user/assignment authorization remain required independently.
- Application SQLAlchemy pool capacity is 15 per process (5 pool + 10 overflow), with 30-second checkout wait. One worker may therefore create up to 15 PostgreSQL connections; include this in Neon connection-limit and memory review. Do not increase worker count without recalculating pool connections and validating the host resources.
- The application stores no uploaded files in the inspected routes. Do not add local file persistence to a Render free web service: its filesystem is ephemeral.

### PostgreSQL and TLS

- `DATABASE_URL` is normalized by `backend/app/core/database_config.py`. Generic `postgresql://` and explicit `postgresql+asyncpg://` URLs are supported; the application always uses asyncpg. For Neon hosts, the helper passes `ssl.create_default_context()` to asyncpg, requiring trusted certificates and hostname verification. Weak cloud TLS modes are rejected; a libpq `sslmode=require` input is replaced with strict verification and emits a credential-free warning.
- asyncpg does not accept the URL `channel_binding` option. The helper removes it explicitly with a warning; do not treat `channel_binding=require` in a provider URL as evidence that channel binding is active. No dependency was added.
- Keep Neon URLs only in private local or service environment configuration, with passwords URL-encoded. `backend/.env.neon.local` is ignored and is not auto-loaded by application settings. For local use, set a process-level `DATABASE_URL` override; never copy cloud credentials into `backend/.env` or commit them.
- Use the Neon pooled URL as the runtime `DATABASE_URL` candidate and the direct URL for controlled migration commands. Set the direct URL only as a process-level `DATABASE_URL` override for Alembic. The Alembic environment shares the same URL/TLS normalization as the application and safely preserves percent-encoded credentials. Do not run migrations through the pooled endpoint.
- Neon documents standard PostgreSQL wire protocol and managed pooling. For SQLAlchemy's asyncpg dialect, validate any pooling endpoint against prepared-statement behavior; SQLAlchemy documents special considerations for PgBouncer/transaction pooling. Do not change pool behavior or driver until an isolated smoke demonstrates a need.
- Run `alembic upgrade head` in an explicitly controlled release step before serving requests. Confirm `alembic current` on the target; never run migration commands against local, retained QA, or historical evidence databases.

#### Neon verification record — 2026-12-12

- Direct and pooled URLs both connected to `neondb` on PostgreSQL 18.7. Their endpoint identifiers matched; the credential file remained ignored and untracked.
- Both client connections negotiated TLS 1.3 with strict certificate and hostname verification. `pg_stat_ssl.ssl` reported `false` on both connections despite the client TLS handshake; that server-side view discrepancy was not independently explained and is retained as a limitation.
- The direct database was empty before migration. Existing Alembic revisions were applied in order and current revision is `4e2d91b6a701`. The resulting public schema has 11 tables, 43 indexes, and 14 foreign keys. That verification snapshot had no application records; the later owner-reported hosted Customer registration means this is no longer a current empty-database claim.
- Read-only smokes passed on direct and pooled endpoints, including transaction read-only state, connection close/reacquire, and repeated parameterized queries through the pooled endpoint. This does not establish sustained load behavior or production pool capacity.
- **Runtime recommendation:** evaluate the pooled endpoint for the app's normal `DATABASE_URL`; keep direct Neon connectivity for migrations. Before production, validate the application's 5 + 10 SQLAlchemy pool against Neon limits and confirm the server-side TLS reporting discrepancy with provider diagnostics if needed.

### Redis and realtime

- The Redis layer requires ordinary key operations, Lua scripting for atomic rate limits, and persistent Pub/Sub subscriptions. Use the Upstash native Redis TCP/TLS endpoint; an HTTP-only REST integration cannot be substituted without changing the Redis architecture and async subscriber implementation.
- A hosted Upstash database is a distinct resource; do not depend on selecting multiple Redis logical DBs for isolation. Put all app keys in the dedicated database and keep `RATE_LIMIT_KEY_PREFIX` scoped to the demo deployment.
- Redis Pub/Sub is ephemeral. It cannot be the source of order truth or a recovery queue; clients already reconcile through REST.
- Render supports WebSocket upgrades on the web-service HTTP port. Connections can close on instance replacement/restart, and free services can sleep when idle. The client reconnect logic obtains a fresh ticket and reconciles; verify this behavior against the deployed proxy and free-tier wake cycle.

## 3. Current free-tier cost and operational limits

The target is **$0/month only while every service remains within its then-current free quota and no paid option is selected**. This is a budget estimate, not a price guarantee. No paid service, custom domain, or payment method is authorized or selected.

- **Render:** Static sites are free. Free web service currently has 0.1 CPU and 512 MB RAM; it sleeps after 15 minutes without inbound HTTP traffic or WebSocket messages and takes about a minute to wake. Free service hours, bandwidth and build-pipeline quotas apply. If bandwidth/build quotas are exceeded without a payment method, services/builds may be suspended; with payment details, overages may incur charges. Render describes free plans as appropriate for hobby/testing, not production. Free service disk is ephemeral. Free Render Postgres has 1 GB storage, expires after 30 days, and has no backups; it is not the proposed PostgreSQL service.
- **Neon Free:** Current documented allowance is 100 compute-hours per project/month, 1 GB storage per project, 5 GB public network transfer per project/month, and scale-to-zero after 5 minutes. Quota exhaustion can suspend compute or reject writes at storage limits; keep a separate export/recovery procedure even for demo data.
- **Upstash Redis Free:** Current page documents 250 MB and 500,000 commands/month. Exceeding free limits can interrupt or throttle operations. Adding a payment method can switch free resources to paid usage; don't add one under the zero-cost objective.
- **Custom domain:** A provider subdomain avoids a domain purchase. A separately purchased domain is outside the $0 estimate.

On a 512 MB Render API instance, 0.1 CPU, an external database, and the stated pool ceiling are tight for a full FastAPI app and WebSockets. No memory/load test exists for this hosted combination. Treat it as an intermittently available, low-volume portfolio demonstration only; establish acceptable latency and memory under real target configuration before linking it publicly.

## 4. GitHub publication and content safety

The repository-state findings below are a **2026-12-11 pre-publication snapshot**. They were superseded when the owner authorized and verified publication to `https://github.com/sarathnivas001-io/smart-queue-management-system`; the old “no remote/not published” statements describe that earlier checkpoint, not the current publication status. This deployment-compatibility task does not modify the remote or Git history.

### Findings

- `.gitignore` excludes `.env`/`.env.*` (with `.env.example` exceptions), Python/Node virtual environments and build output, local databases, logs, dumps, private keys, browser test output, and the temporary `.tmp/` verification directory.
- `backend/.env.example` contained a local-looking literal PostgreSQL password. It has been replaced in this repository with a placeholder. If that value was ever used as a real password outside the example, rotate it before any public release.
- Only `backend/.env.example` and `frontend/.env.example` match the tracked environment-template paths; no real `.env` is tracked. At the 2026-12-11 pre-publication snapshot, the worktree had local changes and no remote; the later authorized privacy review and public GitHub publication superseded that state.
- Local screenshot and verification artifacts are present under `artifacts/`; manually review the exact files selected for a public release. Keep `.tmp/`, QA credential files, database URLs, runtime logs, and test data private.
- A broad secret scanner such as Gitleaks is not installed in this environment, so full-history secret cleanliness is **not certified**. A targeted Git-history search for the literal local password in the example returned no commits, but that is not equivalent to a full history scan.

### Before publishing later repository changes

1. Review `git status --short` and every staged file; preserve existing user changes and exclude private runtime data.
2. Run a dedicated secret scanner across the complete Git history and working tree. Resolve findings by rotating affected secrets; do not rewrite history without explicit approval.
3. Review screenshots/artifacts for account identifiers, database URLs, credentials, private paths, or user data.
4. Confirm owner approval of the exact files and target branch, then publish reviewed changes only with explicit authorization.

## 5. Demonstration access and data safety

Do not expose Super Admin credentials or shared privileged credentials publicly. Do not copy local development, QA, performance, or historical records to cloud services.

**Access model:** keep Super Admin credentials private and out of recruiter access. Public self-registration creates only Customer accounts. If a reviewer needs a ready-made login, share a dedicated Customer credential privately; Customers can create orders, so it is not a read-only account. Keep Canteen Admin and Staff credentials with the owner and demonstrate those workflows by screen share or a separately approved individual account. Never publish shared privileged credentials.

The hosted app allows mutable order/queue and administrative workflows. Customers can create orders and configured admin roles can mutate the catalog. There is no verified read-only admin mode, automatic reset facility, or per-visitor demo tenant. The public URLs therefore do not imply a data-reset guarantee or safe shared administrative access.

### Locally verified cloud demo initialization tooling

The local-only tooling in `backend/app/core/cloud_initialization.py`, `backend/app/core/cloud_demo_seed.py`, `backend/scripts/bootstrap_super_admin.py`, and `backend/scripts/seed_cloud_demo.py` prepares a guarded future initialization. It is not authorization to execute it against the hosted database. No hosted database, hosted Redis, migration, or hosted seed operation is performed by these scripts during ordinary local development.

- Cloud commands require process-level `DATABASE_URL` and `SQMS_ALLOW_CLOUD_INITIALIZATION=true`. They do not load `backend/.env.neon.local` or any dotenv file. They reject localhost, `sqms_local`, `sqms_test_*`, admin databases, Neon pooler hosts, unexpected host/database/user identities, and any revision other than the current single Alembic head. The only accepted endpoint is the separately supplied direct Neon endpoint; TLS uses the existing strict asyncpg `SSLContext` with certificate and hostname checks.
- Before every invocation, the operator must compare the expected endpoint and branch ID in the Neon Console and type the exact branch ID. Neon does not expose the branch ID through the application SQL query used here, so endpoint-to-branch mapping is an operator-confirmed control, not a programmatically proven one. Never infer the branch from the database name alone.
- Create the first active Super Admin separately with `backend/scripts/bootstrap_super_admin.py --cloud`, `SQMS_ALLOW_SUPER_ADMIN_BOOTSTRAP=true`, and the cloud target variables. Existing active Super Admins block bootstrap; an existing Customer cannot be promoted in cloud mode. Password input is hidden and uses the existing Argon2 helper. No migration is run.
- The demo seeder supports `--preflight`, read-only `--dry-run`, and guarded `--execute`. Execute also requires `SQMS_ALLOW_CLOUD_DEMO_SEED=true`, typed confirmation `INITIALIZE SQMS DEMO DATA`, the owner Super Admin ID, and the explicitly supplied existing hosted integration Customer ID. It prompts for eight new passwords without echo and never prints or stores plaintext passwords or hashes.
- The fixed synthetic data is two canteens, two Canteen Admins with one canteen-wide MANAGER assignment each, four counters, four STAFF/OPERATOR accounts assigned one per counter, five categories per canteen, ten menu items per canteen, two new Customers plus the previously registered Customer (three Customers total), and one ACTIVE session per counter beginning at token zero. It creates no orders. All new account and staff-assignment rows receive the existing audit-log event shapes.
- A single PostgreSQL transaction, a database advisory transaction lock, unique synthetic emails/codes, and a private manifest make creation atomic and concurrent attempts safe. The manifest is stored outside the repository and records the verified target, stable record IDs, counts, and dataset fingerprint only. It is ignored by Git even if accidentally placed in the repository. Reruns verify those owned IDs and stable relationships without changing account state, order history, session status, or token counters. A missing manifest plus colliding synthetic identifiers fails closed.
- The manifest is also the recovery record. If the client loses connection during commit, preserve a `prepared` manifest and inspect the exact target and listed IDs before retrying. The tool does not delete rows, reset data, or provide automatic cleanup. Cleanup, if later required, must be a separately reviewed process using the manifest IDs and normal lifecycle rules; never hard-delete orders or historical records.

Focused local verification for this tooling is separate from the standard 61-suite runner. `backend/test_cloud_demo_initialization.py` runs 19 static/guard checks plus one integration scenario; set both `DATABASE_URL` and `SQMS_CLOUD_SEED_TEST_DATABASE_URL` at process scope to a freshly migrated, loopback-only `sqms_test_*` database. The integration scenario verifies no-write dry-run, rollback, concurrent initialization, exact counts/roles/scopes, manifest reconciliation and secret exclusion, Customer preservation, and order/session-state preservation. It never contacts Neon or Redis. The 2026-12-12 run passed 20/20 checks on disposable local PostgreSQL; the separate existing Super Admin governance regression passed all nine pass markers.

For a `prepared` manifest, `--dry-run` accepts only an exact complete owned record set for reconciliation. If it finds zero owned IDs, compare the manifest IDs plus stable demo emails/codes with the confirmed target; only after confirming the transaction left no rows may the operator archive/remove that private manifest and start a new dry-run. Any partial or mismatched set is a stop condition. Never delete application rows to make a retry work.

PowerShell examples for a later, separately approved hosted initialization (all angle-bracket values are placeholders; inject secrets from a private secret manager, not command history):

```powershell
# Run in a fresh PowerShell process from the repository root.
Set-Location '<SQMS_REPOSITORY_ROOT>'
# Inject the direct Neon URL through an approved secret manager; this placeholder is not a usable URL.
$env:DATABASE_URL = '<DIRECT_NEON_URL_FROM_PRIVATE_SECRET_STORE>' # placeholder only; inject the actual value through an approved secret manager
$env:SQMS_ALLOW_CLOUD_INITIALIZATION = 'true'
$env:SQMS_EXPECTED_NEON_HOST = '<EXACT_DIRECT_ENDPOINT_HOST_FROM_NEON_CONSOLE>'
$env:SQMS_EXPECTED_NEON_BRANCH_ID = '<BRANCH_ID_CONFIRMED_IN_NEON_CONSOLE>'
$env:SQMS_EXPECTED_DATABASE = '<EXPECTED_DATABASE_NAME>'
$env:SQMS_EXPECTED_DATABASE_USER = '<EXPECTED_DATABASE_ROLE>'
$env:SQMS_EXPECTED_ALEMBIC_REVISION = '4e2d91b6a701'
$manifest = Join-Path $env:LOCALAPPDATA 'SQMS\demo.sqms-cloud-demo-manifest.json'
New-Item -ItemType Directory -Force (Split-Path $manifest) | Out-Null
backend\.venv\Scripts\python.exe backend\scripts\seed_cloud_demo.py --preflight
# If (and only if) no active Super Admin exists, bootstrap it separately:
$env:SQMS_ALLOW_SUPER_ADMIN_BOOTSTRAP = 'true'
backend\.venv\Scripts\python.exe backend\scripts\bootstrap_super_admin.py --cloud
# Replace 123 and 456 with read-verified account IDs, then review the read-only plan:
backend\.venv\Scripts\python.exe backend\scripts\seed_cloud_demo.py --dry-run --manifest $manifest --owner-super-admin-id 123 --preserve-customer-id 456
# Only after reviewing preflight and dry-run output, and after separate owner authorization:
$env:SQMS_ALLOW_CLOUD_DEMO_SEED = 'true'
backend\.venv\Scripts\python.exe backend\scripts\seed_cloud_demo.py --execute --manifest $manifest --owner-super-admin-id 123 --preserve-customer-id 456
Remove-Item Env:DATABASE_URL, Env:SQMS_ALLOW_CLOUD_INITIALIZATION, Env:SQMS_ALLOW_CLOUD_DEMO_SEED, Env:SQMS_ALLOW_SUPER_ADMIN_BOOTSTRAP, Env:SQMS_EXPECTED_NEON_HOST, Env:SQMS_EXPECTED_NEON_BRANCH_ID, Env:SQMS_EXPECTED_DATABASE, Env:SQMS_EXPECTED_DATABASE_USER, Env:SQMS_EXPECTED_ALEMBIC_REVISION -ErrorAction SilentlyContinue
```

The bootstrap command is a separate one-time action and only succeeds if there is no active Super Admin; if one already exists, skip bootstrap and use that account's authorized workflow instead. Replace numeric IDs with read-verified IDs. The sample command block is documentation only: no cloud values are stored by this tool. Inject `DATABASE_URL` through a private secret manager rather than shell history, keep it and opt-in variables scoped to the short-lived process, then clear them when it closes. This local-tooling authorization does not authorize actual cloud bootstrap or demo-data execution.

After a future authorized seed, verify counts and scopes against the manifest, confirm the existing Customer's role and credential hash remain unchanged, verify four active sessions at token zero, then exercise the customer-to-staff order lifecycle, live queue events, reconnect/REST reconciliation, and role denials. Recruiters should receive no Super Admin login; a Customer account may be shared through a private channel only after the owner accepts that it can create synthetic orders.

## 6. Security assessment against G18/G19

### Present in source (not target-verified)

- Backend RBAC/resource scope, fresh database-backed role checks, server-side order validation, atomic order/token persistence, idempotency, and historical order snapshots.
- Config validation in production requires `DEBUG=false`, a non-placeholder `SECRET_KEY` of at least 32 characters, exact HTTPS CORS origins, exact allowed hosts, a valid explicit proxy mode, positive rate-limit settings, Redis-backed rate limiting, single-use WebSocket tickets, and fail-closed ticket consumption. CIDR mode rejects malformed/catch-all ranges; Render mode requires runtime markers and exact hostname/HTTPS URL agreement.
- CORS allows credentials and is configured from `CORS_ALLOWED_ORIGINS`; origins must be exact and limited to the single intended frontend.
- Security headers include CSP, `X-Content-Type-Options`, frame denial, `Referrer-Policy`, and `Permissions-Policy`; Render mode sets the ASGI scheme from validated `RENDER_EXTERNAL_URL`, not request headers, so the existing HSTS middleware emits HSTS. Render edge HTTPS redirect and HSTS behavior still need live staging verification.
- Readiness checks configured PostgreSQL and Redis. `/metrics` is disabled by default and network-restricted when enabled.

### Still required before a public demonstration

- G18 is **PASS for documented development behavior only**. Production rate-limit capacity must be measured using expected demo concurrency, shared NAT behavior, login/order/admin bursts, reconnects, worker count, and Redis latency/quotas.
- G19 remains **BLOCKED** until the deployment target is approved and target-specific HTTPS/WSS, proxy trust, CORS/hosts, headers, secret storage/rotation, database/Redis TLS, readiness, logging/redaction, recovery, capacity, and live security checks pass.
- Set backend variables in the Render backend service's environment/secrets; frontend `VITE_*` values are public build configuration:

| Backend variable | Demonstration deployment value |
| --- | --- |
| `ENVIRONMENT` | `production` |
| `DEBUG` | `false` |
| `DATABASE_URL` | Dedicated synthetic Neon PostgreSQL asyncpg URL with TLS required. |
| `REDIS_URL` | Dedicated Upstash native TLS Redis URL. |
| `SECRET_KEY` | Newly generated random secret (32+ characters), never reused from local/test environments. |
| `CORS_ALLOWED_ORIGINS` | JSON list containing only the deployed frontend `https://` origin. |
| `ALLOWED_HOSTS` | JSON list containing the exact backend hostname. |
| `PROXY_MODE` | `render_conservative`; no forwarded client IP is trusted. This mode requires Render's automatic runtime markers. |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1,::1`; additionally run Uvicorn with `--no-proxy-headers`. This overrides Render Python's documented `*` default. |
| `TRUSTED_PROXY_IPS` | Empty/unset for `render_conservative`. Set only for `trusted_cidrs` after obtaining a verified immediate-peer CIDR list. |
| `REDIS_SINGLE_USE_TICKETS` | `true` |
| `REDIS_TICKET_FAIL_CLOSED` | `true` |
| `RATE_LIMIT_ENABLED` | `true` |
| `METRICS_ENABLED` | `false` (enforced for Render conservative mode). |

Render supplies `RENDER=true`, `RENDER_SERVICE_ID`, `RENDER_EXTERNAL_HOSTNAME`, and `RENDER_EXTERNAL_URL`; SQMS validates these before enabling `render_conservative`. Set `ALLOWED_HOSTS` to the exact backend hostname and `CORS_ALLOWED_ORIGINS` to the exact deployed frontend origin. WebSocket Origin checks use that same explicit frontend-origin list. The backend's `/health/ready` is the Render health-check path. Do not add `X-Forwarded-For` trust until the immediate ingress peer can be authenticated and private/direct requests are separately constrained.

**Render conservative-mode limit:** all unauthenticated visitors that arrive through the same socket peer share the IP component of login and WebSocket limits. Account identity remains a separate login bucket; authenticated reads, orders, and administrative actions retain user-ID buckets. This is spoof-resistant but can cause cross-user throttling and is not G18 production capacity evidence.

For `render_conservative`, do **not** add Render or Cloudflare addresses to Uvicorn's forwarded-header allowlist. Set `FORWARDED_ALLOW_IPS=127.0.0.1,::1` and keep `--no-proxy-headers`; the app derives only the external scheme from the validated Render URL and takes HTTP/WebSocket client identity from the socket peer. This avoids accepting forwarded identity from either public or private-network callers. It does not recover a visitor's actual IP, and shared socket peers can cause cross-visitor throttling.

Render inbound IP rules are not an ingress-proxy identity mechanism: they filter public callers before the service and do not apply to private-network requests. Service-level rules also require Scale or Enterprise, so they are not a zero-cost replacement for verified proxy CIDRs.

### Bounded Render proxy/security acceptance (not completed)

The owner reports that an initial deployment/startup smoke and eight Customer frontend checks passed; that evidence did not include this bounded proxy/security procedure. Run remaining checks only after separate approval, using the existing approved synthetic resources, one backend worker, and no production data. Do not create a public diagnostic route or log raw request headers. Keep `RATE_LIMIT_ENABLED=true`, use existing thresholds, keep `METRICS_ENABLED=false`, and leave Stage 12.2 deferred.

1. **Configuration and startup:** Set the environment/configuration in the table below, use the exact backend hostname in `ALLOWED_HOSTS`, the exact frontend HTTPS origin in `CORS_ALLOWED_ORIGINS`, and `/health/ready` as the health-check path. Confirm startup succeeds with Render's runtime markers, fails if they are missing/mismatched, and does not accept `FORWARDED_ALLOW_IPS=*` in production. Apply migrations only to the newly approved synthetic database as a separate release operation.
2. **Host, HTTPS and headers:** Make one HTTP request and confirm Render returns a 301/308 to the same host over HTTPS without a loop. Confirm HTTPS `/health/ready` returns 200 and includes `Strict-Transport-Security: max-age=31536000; includeSubDomains`; `/health/live` returns 200. Confirm an unlisted Host is rejected. Test a CORS preflight from the exact frontend origin and one unlisted origin; only the configured origin may receive `Access-Control-Allow-Origin`.
3. **Spoofed forwarded headers and login limits:** From one controlled public client, keep connections as stable as possible and submit six invalid login attempts within one 60-second window, using a different synthetic email per request and varying/duplicating `X-Forwarded-For` values (including loopback and unrelated test addresses). With the default login limit of five, the first five should reach ordinary invalid-credential handling and the sixth should receive 429 with `Retry-After`; changing XFF must not create a new quota. Repeat from a controlled private-network caller, if one already exists, using different forged XFF values. Do not expose a route or response field that returns the selected identity. If the peer changes across requests and the IP limit cannot be shown to hold, record that limitation and keep G18/G19 open.
4. **WebSocket and tickets:** From the exact configured frontend origin, obtain a short-lived ticket and establish WSS; confirm the normal authenticated connection acknowledgement. Confirm an unlisted, missing, or duplicate Origin is rejected with policy close 1008 even when a valid ticket is supplied; confirm a ticket replay is rejected. Use 11 distinct synthetic accounts with fresh tickets within one 60-second window to exercise the default 10-attempt WebSocket peer limit; the extra handshake should be rejected with close code 1013. Keep Redis fail-closed and verify that ticket consumption remains single-use.
5. **Metrics and direct/private path:** Confirm `/metrics` returns 404 from the public URL with and without forged XFF. If an already-authorized private Render caller is available, send a request with forged forwarding headers and confirm it cannot affect the public client's rate-limit bucket or change HTTPS/HSTS behavior. If that private path cannot be checked without creating an additional resource, record it as unverified and do not claim G19.
6. **Cleanup and evidence:** Use only synthetic identities and task-created records, then remove those synthetic records using the approved staging cleanup procedure. Keep secrets out of output. Record request status/close codes, allowed-origin behavior, TLS/redirect/HSTS observations, readiness, Redis ticket replay, and any quota limitation. Stop the staging service when the bounded review ends.

**Reject the Render-specific deployment profile and keep the Render deployment blocked** if production accepts wildcard proxy trust, XFF changes a rate-limit identity/outcome, an unlisted/missing Origin is accepted, a ticket replay succeeds, metrics is publicly available, host/HTTPS protections fail, or the controlled private path can forge an identity. A staging run can validate the conservative design's observed behavior but cannot prove true visitor-IP attribution or production rate-limit capacity. Do not mark G18 or G19 passed from this procedure alone.

## 7. Remaining hosted acceptance sequence

1. The public GitHub repository and Render/Neon/Upstash resources already exist. Confirm owner access, current resource purpose, region, quotas, and configuration; do not provision replacements without a separate decision.
2. Preserve the reviewed public repository and secret-scan results. Any future code change still requires review, relevant tests, and separate publication authorization.
3. Confirm the existing Neon and Upstash resources are dedicated to this portfolio demo. Keep local, manual-QA, performance, and historical databases isolated.
4. Direct/pooled Neon connectivity, TLS, migrations, and owner-reported Upstash connection/Pub/Sub startup are recorded above. Remaining command/quota, export/recovery, and workload checks require approved bounded synthetic tests.
5. Review current Render variables in provider controls without copying secrets to source or logs. Retain `PROXY_MODE=render_conservative`, `FORWARDED_ALLOW_IPS=127.0.0.1,::1`, enabled rate limits, fail-closed single-use tickets, disabled metrics, and Uvicorn `--no-proxy-headers`. Do not set guessed proxy CIDRs.
6. Neon schema initialization at Alembic head was previously verified. Before future data work, reconfirm endpoint, branch, database, role, TLS, and migration head. Use the guarded target check; demo seeding does not run migrations.
7. The owner reports startup/readiness, Redis Pub/Sub subscription, and eight Customer frontend checks passed. Complete the bounded HTTPS/HSTS, spoofed-header, WebSocket Origin/ticket, role-scope, readiness, and redacted-log checks. Measure shared-peer rate-limit contention before broad recruiter access.
8. The frontend and backend are already hosted at the URLs at the top of this document. Verify refresh/deep links, browser console/network behavior, and customer-to-staff workflows in the deployed build.
9. Hosted demo data has not been initialized by this tooling work. After separate explicit authorization, run target preflight, read-only dry-run, and transactional seed. Verify order fulfillment, live queue updates, reconnect/REST reconciliation, role denials, and manual lifecycle recovery. Do not share privileged credentials.
10. Complete G18 workload/capacity review and target-specific G19 checks. Review provider quotas, cold starts, failure behavior, data export, and spend controls. Do not label the service production-ready from the initial hosted smoke.

No platform configuration file is maintained; the current services are configured in provider dashboards. Render does not supply an authoritative inbound proxy CIDR allowlist for this design, so retain the conservative no-forwarded-identity mode rather than adding guessed ranges.

## 8. Deferred scope and preserved records

- UI redesign and owner-reported local application acceptance remain complete; this work makes no UI or business-logic changes.
- Stage 12.2 remains deferred and unaccepted. No Prometheus/Grafana services were started. The original Stage 12.2 report and detailed local verification evidence are retained locally and excluded from public publication.
- The historical Stage 11.5 order-fingerprint incident and affected records remain preserved. Do not copy the records or evidence database into the hosted demo.
- The initial Render/Neon/Upstash portfolio deployment exists. This tooling work did not contact or mutate it, change provider configuration, or initialize hosted demo data. No paid plan, Stage 12.3, or Milestone 13 was started. G18/G19 remain unverified for production.

## Provider references

- [Render free-plan limits](https://render.com/docs/free), [web services and port binding/TLS termination](https://render.com/docs/web-services), [environment variables](https://render.com/docs/environment-variables), [Python version selection](https://render.com/docs/python-version), [inbound IP rules](https://render.com/docs/inbound-ip-rules), [WebSockets](https://render.com/docs/websocket), [static-site SPA rewrites](https://render.com/docs/redirects-rewrites), and [compute-plan specs](https://render.com/docs/compute-plans). See the [Python 3.11.18 release notes](https://www.python.org/downloads/release/python-31118/) for its source-only security-release status.
- [Neon Free-plan limits](https://neon.com/docs/introduction/free-plan-limits), [Neon connection pooling](https://neon.com/docs/connect/connection-pooling), and [Neon connection strings](https://neon.com/docs/connect/connect-from-any-app).
- [Upstash Redis pricing and free quota](https://upstash.com/pricing/redis), [Redis protocol compatibility](https://upstash.com/docs/redis/overall/compatibility), [TLS security](https://upstash.com/docs/redis/features/security), and [TCP Pub/Sub](https://upstash.com/docs/redis/commands/pub-sub/subscribe).
- [SQLAlchemy asyncpg dialect](https://docs.sqlalchemy.org/en/21/dialects/postgresql.html#asyncpg).
