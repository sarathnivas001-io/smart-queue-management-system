# SQMS Portfolio Deployment Readiness

**Assessment date:** 2026-12-12
**Status:** The Neon database connection and schema initialization are verified. The SQMS application has not been deployed; Render and Upstash have not been configured.
**Intent:** Public portfolio demonstration with synthetic data, not a live institutional or commercial canteen.

## 1. Hosting assessment

| Proposed component | Assessment from SQMS source | Conditions and limitations |
| --- | --- | --- |
| Render Static Site | **Compatible.** Vite produces static output in `frontend/dist`; React Router uses browser history. | Configure build root `frontend`, `npm ci`, `npm run build`, publish `dist`, and add `/*` rewrite to `/index.html`. Set the three `VITE_*` values at build time; they are public. The live API hostname is not known yet. |
| Render Web Service | **Source-compatible in conservative mode; not live-verified.** FastAPI/Uvicorn can bind `0.0.0.0` and the platform `PORT`; the application exposes HTTP health routes and WebSockets on the same app. | Run one worker/instance, use `/health/ready`, and disable Uvicorn proxy-header processing. SQMS ignores forwarded client-IP headers in `render_conservative` mode because Render does not publish an authoritative inbound proxy CIDR list and private-network requests can bypass Cloudflare. Client rate limits therefore use the socket peer and can be shared among visitors. |
| Neon PostgreSQL | **Direct and pooled connectivity plus schema initialization verified.** SQMS uses PostgreSQL, SQLAlchemy async, and `asyncpg`; both Neon endpoints passed strict client-side TLS checks. | Use the pooled endpoint for runtime evaluation and the direct endpoint for Alembic. Connectivity, parameterized-query, and migration checks were smoke tests, not workload or production-capacity validation. |
| Upstash Redis | **Promising protocol-level fit; runtime unverified.** SQMS uses Redis TCP for `PING`, Lua `EVAL` rate-limit checks, `SET ... NX EX` single-use tickets, and long-lived Pub/Sub `SUBSCRIBE`/`PUBLISH`. Upstash documents TLS Redis TCP and Pub/Sub commands. | Use the native TLS Redis URL (`rediss://`), not its REST endpoint: SQMS holds a persistent Pub/Sub subscription. Use the database's default logical DB (`/0`); verify URL/DB selection and all used commands in a disposable account. Track the monthly command cap. |
| GitHub | **Repository setup not ready for publication.** The local Git worktree has extensive uncommitted changes and no remote is configured. | Owner must review the final tracked/untracked file set and approve a public repository and push. Do not rewrite history. A dedicated full-history secret scan remains required before publication. |

This is not a full application deployment or a provider guarantee. Neon database connectivity, TLS, and schema results are recorded below. Public provider limits can change; reconfirm them in the dashboards immediately before service creation.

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
- The direct database was empty before migration. Existing Alembic revisions were applied in order and current revision is `4e2d91b6a701`. The resulting public schema has 11 tables, 43 indexes, and 14 foreign keys; the 10 application tables contain no records.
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

## 4. GitHub and public repository readiness

The repository-state findings below are a **2026-12-11 pre-publication snapshot**. They were superseded when the owner authorized and verified publication to `https://github.com/sarathnivas001-io/smart-queue-management-system`; the old “no remote/not published” statements describe that earlier checkpoint, not the current publication status. This deployment-compatibility task does not modify the remote or Git history.

### Findings

- `.gitignore` excludes `.env`/`.env.*` (with `.env.example` exceptions), Python/Node virtual environments and build output, local databases, logs, dumps, private keys, browser test output, and the temporary `.tmp/` verification directory.
- `backend/.env.example` contained a local-looking literal PostgreSQL password. It has been replaced in this repository with a placeholder. If that value was ever used as a real password outside the example, rotate it before any public release.
- Only `backend/.env.example` and `frontend/.env.example` match the tracked environment-template paths; no real `.env` is tracked. The current working tree contains many modified and untracked project files. No Git remote is configured, and nothing was published.
- Local screenshot and verification artifacts are present under `artifacts/`; manually review the exact files selected for a public release. Keep `.tmp/`, QA credential files, database URLs, runtime logs, and test data private.
- A broad secret scanner such as Gitleaks is not installed in this environment, so full-history secret cleanliness is **not certified**. A targeted Git-history search for the literal local password in the example returned no commits, but that is not equivalent to a full history scan.

### Before making a repository public

1. Review `git status --short` and every staged file; preserve existing user changes and exclude private runtime data.
2. Run a dedicated secret scanner across the complete Git history and working tree. Resolve findings by rotating affected secrets; do not rewrite history without explicit approval.
3. Review screenshots/artifacts for account identifiers, database URLs, credentials, private paths, or user data.
4. Confirm owner approval of repository visibility and selected branch, then create a reviewed commit and publish only with explicit approval.

## 5. Demonstration access and data safety proposal

Do not expose Super Admin credentials or shared privileged credentials publicly. Do not copy local development, QA, performance, or historical records to cloud services.

**Recommended model for owner approval:** an isolated synthetic demo database; a fixed, seeded canteen/menu/session fixture; public self-registration restricted by existing behavior to Customer; short-lived, owner-created Staff and Canteen Admin demo accounts shared only through a controlled channel; no Super Admin account exposed to visitors; and a documented, manually initiated synthetic-data reset procedure. Use unique accounts for any reviewer who needs privileged workflow access rather than a shared admin password.

The current app allows mutable order/queue and administrative workflows. Anonymous visitors with customer accounts can create shared orders, and the configured admin roles can mutate the catalog. There is no verified read-only admin mode, automatic reset facility, or per-visitor demo tenant in the current scope. A reset procedure and account access controls must be designed and verified before public access. This proposal does not change registration, authorization, or business logic; obtain owner approval before any such change.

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

### Bounded Render staging verification (not yet run)

Run this only after separate deployment approval, using an isolated synthetic staging database and Redis instance, one backend worker, and no production/demo data. Do not create a public diagnostic route or log raw request headers. Keep `RATE_LIMIT_ENABLED=true`, use existing thresholds, keep `METRICS_ENABLED=false`, and leave Stage 12.2 deferred.

1. **Configuration and startup:** Set the environment/configuration in the table below, use the exact backend hostname in `ALLOWED_HOSTS`, the exact frontend HTTPS origin in `CORS_ALLOWED_ORIGINS`, and `/health/ready` as the health-check path. Confirm startup succeeds with Render's runtime markers, fails if they are missing/mismatched, and does not accept `FORWARDED_ALLOW_IPS=*` in production. Apply migrations only to the newly approved synthetic database as a separate release operation.
2. **Host, HTTPS and headers:** Make one HTTP request and confirm Render returns a 301/308 to the same host over HTTPS without a loop. Confirm HTTPS `/health/ready` returns 200 and includes `Strict-Transport-Security: max-age=31536000; includeSubDomains`; `/health/live` returns 200. Confirm an unlisted Host is rejected. Test a CORS preflight from the exact frontend origin and one unlisted origin; only the configured origin may receive `Access-Control-Allow-Origin`.
3. **Spoofed forwarded headers and login limits:** From one controlled public client, keep connections as stable as possible and submit six invalid login attempts within one 60-second window, using a different synthetic email per request and varying/duplicating `X-Forwarded-For` values (including loopback and unrelated test addresses). With the default login limit of five, the first five should reach ordinary invalid-credential handling and the sixth should receive 429 with `Retry-After`; changing XFF must not create a new quota. Repeat from a controlled private-network caller, if one already exists, using different forged XFF values. Do not expose a route or response field that returns the selected identity. If the peer changes across requests and the IP limit cannot be shown to hold, record that limitation and keep G18/G19 open.
4. **WebSocket and tickets:** From the exact configured frontend origin, obtain a short-lived ticket and establish WSS; confirm the normal authenticated connection acknowledgement. Confirm an unlisted, missing, or duplicate Origin is rejected with policy close 1008 even when a valid ticket is supplied; confirm a ticket replay is rejected. Use 11 distinct synthetic accounts with fresh tickets within one 60-second window to exercise the default 10-attempt WebSocket peer limit; the extra handshake should be rejected with close code 1013. Keep Redis fail-closed and verify that ticket consumption remains single-use.
5. **Metrics and direct/private path:** Confirm `/metrics` returns 404 from the public URL with and without forged XFF. If an already-authorized private Render caller is available, send a request with forged forwarding headers and confirm it cannot affect the public client's rate-limit bucket or change HTTPS/HSTS behavior. If that private path cannot be checked without creating an additional resource, record it as unverified and do not claim G19.
6. **Cleanup and evidence:** Use only synthetic identities and task-created records, then remove those synthetic records using the approved staging cleanup procedure. Keep secrets out of output. Record request status/close codes, allowed-origin behavior, TLS/redirect/HSTS observations, readiness, Redis ticket replay, and any quota limitation. Stop the staging service when the bounded review ends.

**Reject the Render-specific deployment profile and keep the Render deployment blocked** if production accepts wildcard proxy trust, XFF changes a rate-limit identity/outcome, an unlisted/missing Origin is accepted, a ticket replay succeeds, metrics is publicly available, host/HTTPS protections fail, or the controlled private path can forge an identity. A staging run can validate the conservative design's observed behavior but cannot prove true visitor-IP attribution or production rate-limit capacity. Do not mark G18 or G19 passed from this procedure alone.

## 7. Deployment sequence after separate approval

1. Approve the public GitHub repository, branch, Render/Neon/Upstash accounts, service names/regions, zero-cost limits, and the demonstration-account model. No provider account or resource is selected here.
2. Review the worktree and scan full Git history plus selected screenshots/artifacts. Rotate any real credential ever committed. Publish the approved code only after this review.
3. Create a **new dedicated** Neon database and Upstash Redis database in appropriate nearby regions. Keep synthetic demo data separate from local, manual-QA, performance, and historical databases.
4. Validate Neon connection/TLS/asyncpg behavior and current connection limits; validate Upstash TLS, Lua `EVAL`, `SET NX EX`, `PING`, and persistent Pub/Sub with a disposable smoke test. Check quotas and alert thresholds.
5. Set backend secret/config variables using exact provisioned URLs and hostnames. For staging use `PROXY_MODE=render_conservative`, `FORWARDED_ALLOW_IPS=127.0.0.1,::1`, and the documented no-proxy Uvicorn command. Do not set guessed proxy CIDRs.
6. The configured Neon database is initialized at the current Alembic head. Before connecting an application, reconfirm the target project and `alembic current`; use the direct endpoint for migrations to any new target. Verify backups/export and recovery steps before exposing the API.
7. Deploy the backend from `backend/`, one worker/instance, using the exact build/start commands above and `/health/ready`. Verify HTTPS redirect/TLS, HSTS, spoofed-header resistance, host/CORS/Origin checks, readiness and redacted logs. Measure shared-peer rate-limit contention before any public demonstration.
8. Deploy the static frontend from `frontend/`; build with `npm ci`/`npm run build`, publish `dist`, add SPA rewrite `/* -> /index.html`, and inject public API/backend HTTPS plus WebSocket WSS URLs at build time.
9. Seed only approved synthetic demo data and role-scoped accounts. Confirm no privileged credentials are exposed. Verify customer order-to-staff fulfillment, queue updates, reconnect/REST reconciliation, role denial, reset/recovery and mobile/desktop entry paths.
10. Complete G18 workload/capacity review and target-specific G19 checks. Review provider quotas, cold starts, failure behavior, data export, and account spend controls. Publish a live URL only after a separate explicit go-live approval.

No platform configuration file was added: service identifiers, frontend/API hostnames, and trusted proxy ranges are unknown, so a checked-in placeholder blueprint could build or provision incorrectly. Once those choices are approved and verified, create the smallest tested platform configuration.

## 8. Deferred scope and preserved records

- UI redesign and owner-reported application acceptance remain complete; this preparation makes no UI or business-logic changes.
- Stage 12.2 remains deferred and unaccepted. No Prometheus/Grafana services were started. The original Stage 12.2 report and detailed local verification evidence are retained locally and excluded from public publication.
- The historical Stage 11.5 order-fingerprint incident and affected records remain preserved. Do not copy the records or evidence database into the hosted demo.
- No Stage 12.3, Milestone 13, cloud resource, payment plan, or deployment was started.

## Provider references

- [Render free-plan limits](https://render.com/docs/free), [web services and port binding/TLS termination](https://render.com/docs/web-services), [environment variables](https://render.com/docs/environment-variables), [Python version selection](https://render.com/docs/python-version), [inbound IP rules](https://render.com/docs/inbound-ip-rules), [WebSockets](https://render.com/docs/websocket), [static-site SPA rewrites](https://render.com/docs/redirects-rewrites), and [compute-plan specs](https://render.com/docs/compute-plans). See the [Python 3.11.18 release notes](https://www.python.org/downloads/release/python-31118/) for its source-only security-release status.
- [Neon Free-plan limits](https://neon.com/docs/introduction/free-plan-limits), [Neon connection pooling](https://neon.com/docs/connect/connection-pooling), and [Neon connection strings](https://neon.com/docs/connect/connect-from-any-app).
- [Upstash Redis pricing and free quota](https://upstash.com/pricing/redis), [Redis protocol compatibility](https://upstash.com/docs/redis/overall/compatibility), [TLS security](https://upstash.com/docs/redis/features/security), and [TCP Pub/Sub](https://upstash.com/docs/redis/commands/pub-sub/subscribe).
- [SQLAlchemy asyncpg dialect](https://docs.sqlalchemy.org/en/21/dialects/postgresql.html#asyncpg).
