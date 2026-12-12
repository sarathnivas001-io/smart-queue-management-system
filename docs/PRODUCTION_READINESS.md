# Provider-Independent Production Readiness Specification

**Status:** proposed deployment specification; no provider, target, secrets, purchase, or public deployment has been selected or authorized. See `VERIFICATION_GATES.md` G19.

## Target topology

- Serve the React/Vite production build as static assets behind an HTTPS reverse proxy or equivalent CDN/web tier.
- Run the existing FastAPI modular monolith in multiple workers behind that proxy. Keep PostgreSQL as the authoritative system of record and Redis for explicitly documented distributed runtime functions such as Pub/Sub, single-use WebSocket tickets, and shared rate limiting.
- Keep PostgreSQL, Redis, and worker administration endpoints on private network segments. Only the HTTPS edge is internet-facing. The edge must enforce request-size/time limits and forward client IP metadata only from configured trusted proxy hops.
- Do not split services or change the current React/Vite, FastAPI, PostgreSQL, or Redis architecture as part of this specification.

## Configuration and secrets

- Supply database, Redis, signing-key, CORS, trusted-host, proxy mode, environment, and observability settings through the deployment environment or a managed secret facility. Do not commit production `.env` files or print credentials in logs.
- Require a high-entropy signing key in production; validate required values and reject unsafe placeholders or development defaults at startup.
- Configure explicit HTTPS frontend origins. Do not use wildcard credentialed CORS. Use one client-identity resolver: `direct` for local development, `trusted_cidrs` only with verified non-catch-all peer networks, or a platform-specific conservative mode that ignores forwarded identity when ingress cannot be authenticated. Run Uvicorn with proxy-header handling disabled so it cannot normalize the same headers a second time.
- Make Redis single-use-ticket and fail-closed settings explicit for production. Shared rate limits must remain enabled across workers. A Redis failure must not silently remove security limits.
- Keep development defaults separate from the deployment profile. Missing deployment-specific inputs keep G19 open rather than being filled with guesses.

## HTTP and browser security

- Enforce HTTPS at the edge and configure HSTS there only after HTTPS is confirmed end to end.
- Add applicable response headers: `X-Content-Type-Options: nosniff`, clickjacking protection compatible with the application, a reviewed `Content-Security-Policy`, `Referrer-Policy`, and a restrictive `Permissions-Policy`.
- Restrict accepted hostnames. Do not trust client-supplied `X-Forwarded-For` or `Forwarded` headers unless the immediate peer is an explicitly trusted proxy. For the current Render portfolio target, `render_conservative` uses validated Render HTTPS runtime configuration for the ASGI scheme but ignores forwarded IP/proto headers; it therefore avoids spoofing at the cost of shared socket-peer rate-limit buckets. This configuration is code-verified but not target-verified.
- Preserve backend authentication, RBAC, canteen/counter scope checks, WebSocket ticket validation, private order event payloads, and server-authoritative order prices.
- Require exactly one WebSocket `Origin` matching the configured frontend origin outside local development. Origin validation mitigates cross-site WebSocket initiation and does not replace the signed, single-use ticket or backend authorization.
- Keep CORS limited to the production frontend origins and required methods/headers. Avoid broad origins and unnecessary methods.

## Data integrity, backup, and recovery

- PostgreSQL is authoritative. Use managed or otherwise monitored backups with encryption in transit/at rest, retention, and access controls appropriate to the data classification.
- Define recovery point and recovery time objectives before launch. Document point-in-time recovery/WAL handling, backup retention, restore ownership, and incident escalation.
- Perform a restore rehearsal in an isolated non-production environment before production approval. Verify migrations, order/item snapshots, idempotency constraints, sessions, and historical records after restoration.
- Redis data is runtime state, not the authoritative order history. Define its persistence/eviction policy per usage; never depend on Redis Pub/Sub for durable event recovery. Reconcile clients through PostgreSQL-backed REST reads after reconnect.
- Use reviewed migration/rollback procedures and backups before any production schema change. This project currently has no authorization to run production migrations.

## Availability and observability

- Provide separate liveness and readiness checks: process liveness, PostgreSQL connectivity, and Redis dependency readiness according to each endpoint's required security behavior. Do not report a healthy database/Redis state from a process-only health response.
- Emit structured logs with timestamp, severity, service/worker identity, request/correlation ID, route, response status, and duration. Redact authorization headers, tickets, passwords, signing keys, connection strings, and sensitive personal data.
- Monitor API errors/latency, database pool saturation and transaction failures, Redis health/reconnects, rate-limit rejections, WebSocket connections/revocations, and backup/restore outcomes.
- Alert on sustained failures and capacity thresholds. Establish capacity targets using measured peak-hour traffic before declaring the approved rate limits production-ready.

## Release and operational controls

- Build the frontend from the locked dependency manifest; deploy the immutable build artifact. Use health-gated rollout and a documented rollback to the preceding known-good artifact.
- Run the isolated regression suite, production build, security/configuration checks, and migration review before release approval. Do not weaken a gate to complete a deployment.
- Keep deployment credentials outside the repository and rotate them through the approved secret-management process.
- Document incident ownership, access review, patching, log retention, backup verification, and recovery contacts before production launch.

## Local verification scope

Local checks may validate settings parsing and production-mode startup guards using synthetic values, CORS rejection of an unconfigured origin, host/proxy trust rules, response headers, readiness behavior, redaction, and Redis-outage rate-limit behavior using isolated local services. Local checks cannot prove actual TLS termination, provider backup durability, production capacity, external network isolation, or recovery objectives. Those remain open until an actual target is approved and verified.
