# Smart Queue Management System

SQMS is a portfolio demonstration of a campus dining queue and order-management application. Customers browse menus and place orders before arriving at a counter; staff advance tokens and fulfill orders; canteen administrators configure their operation; and Super Admins govern accounts and canteens.

This repository demonstrates application engineering and verification. An initial hosted portfolio deployment is available at [SQMS Web](https://sqms-web-g3lg.onrender.com), backed by [SQMS API](https://sqms-api-d752.onrender.com), Neon PostgreSQL, and Upstash Redis. The owner reports successful startup/readiness and eight hosted frontend integration checks. Full hosted application acceptance and production readiness have not been established. SQMS is not a commercial food-service product or a production-scale service.

## What it demonstrates

- Four role-based experiences: Customer, Staff, Canteen Admin, and Super Admin.
- Canteen, counter, category, menu, staff-assignment, and service-session management.
- Customer menu browsing, cart, checkout, order history, and live order tracking.
- Staff queue progression and order preparation/fulfillment.
- Server-validated prices and availability, immutable order-item snapshots, idempotent order creation, and atomic token/order persistence.
- REST reconciliation plus authenticated WebSocket notifications for queue and order updates.
- Light and dark themes and responsive layouts.

## Roles and workflows

1. A Super Admin creates canteens and grants administrative access.
2. A Canteen Admin configures counters, staff assignments, categories, menu items, and service sessions.
3. A Customer selects a canteen and counter, places an order, receives a queue token, and tracks progress.
4. Staff prepare orders and advance the queue; persisted PostgreSQL state remains authoritative if a realtime message is missed.

The frontend route guards improve navigation, while backend authorization and resource-scope checks enforce access. Public self-registration creates customer accounts; privileged roles are managed through authorized administrative workflows.

## Technology and architecture

- **Frontend:** React 18, JavaScript/JSX, React Router, Vite.
- **Backend:** Python 3.11-compatible dependency set, FastAPI, Uvicorn, SQLAlchemy async, Alembic, asyncpg.
- **Data:** PostgreSQL is the durable system of record. Redis provides shared rate-limit counters, single-use WebSocket tickets in production configuration, and transient Pub/Sub events.
- **Realtime:** Browser obtains a short-lived ticket over REST, then connects to the authenticated WebSocket endpoint. Clients reconnect and reconcile through REST; Redis Pub/Sub is not durable storage.

```mermaid
flowchart LR
  Browser[React and Vite SPA] -->|HTTPS REST| API[FastAPI]
  Browser <-->|WSS ticket-authenticated events| API
  API -->|SQLAlchemy async and Alembic| PG[(PostgreSQL)]
  API -->|rate limits, tickets, Pub/Sub| Redis[(Redis-compatible service)]
```

## Local setup

Prerequisites: Python 3.11 (verified locally at 3.11.9), Node.js/npm, PostgreSQL, and a Redis-compatible service. Install platform requirements separately.

### Backend

From the repository root in PowerShell:

```powershell
py -3.11 -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements.txt
Copy-Item backend/.env.example backend/.env
```

Edit the private `backend/.env`: set a working local PostgreSQL URL, Redis URL, and a private random `SECRET_KEY` of at least 32 characters. Add PostgreSQL credentials to this private file if your local server requires them. Never commit this file. The example uses loopback services and contains no password or signing secret.

Apply migrations from the backend directory:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m alembic -c alembic.ini upgrade head
Set-Location ..
```

Start the API in one terminal from the repository root:

```powershell
backend/.venv/Scripts/python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --reload
```

### Frontend

In a second terminal:

```powershell
Set-Location frontend
npm ci
npm run dev -- --host 127.0.0.1
```

Open the Vite URL printed in the terminal (normally `http://127.0.0.1:3000` for this project configuration). If using a different frontend origin, add that exact origin to private backend `CORS_ALLOWED_ORIGINS`.

The frontend's public, build-time settings are `VITE_API_BASE_URL`, `VITE_BACKEND_BASE_URL`, and `VITE_WS_BASE_URL`; examples are in [`frontend/.env.example`](frontend/.env.example). They must never contain secrets. Production sites use HTTPS and WSS URLs.

## Configuration reference

Backend settings are read from environment variables and private `backend/.env`. Key settings:

| Variable | Purpose |
| --- | --- |
| `ENVIRONMENT`, `DEBUG` | Runtime mode; production requires `DEBUG=false`. |
| `DATABASE_URL` | SQLAlchemy async PostgreSQL connection URL. |
| `REDIS_URL` | Redis-compatible connection URL. Use TLS in hosted environments. |
| `SECRET_KEY` | JWT signing secret; production rejects placeholders and values shorter than 32 characters. |
| `CORS_ALLOWED_ORIGINS` | Exact allowed browser origins; production requires explicit HTTPS origins. |
| `ALLOWED_HOSTS` | Host-header allowlist; production disallows wildcards and local hosts. |
| `TRUSTED_PROXY_IPS` | Explicit proxy CIDRs trusted for client-IP extraction. Never set to a blanket wildcard. |
| `RATE_LIMIT_ENABLED` | Shared Redis-backed request protection; production requires it enabled. |
| `REDIS_SINGLE_USE_TICKETS`, `REDIS_TICKET_FAIL_CLOSED` | Production WebSocket tickets must be single-use and fail closed. |
| `METRICS_ENABLED`, `METRICS_ALLOWED_NETWORKS` | Optional restricted metrics endpoint; leave disabled for a public demo unless separately secured. |

The full local template is [`backend/.env.example`](backend/.env.example). Do not paste secrets into issue trackers, screenshots, logs, frontend variables, or Git.

## Verification

Recorded project evidence (scope and limitations are documented in the [public verification summary](docs/public/PROJECT_VERIFICATION_SUMMARY.md)):

- Backend regression: 50/50 suites passed, 1,238 pass markers, zero assertion failures or blocked suites.
- Frontend regression scripts: 13/13 passed.
- Vite production build passed.
- Stage 12.1 expanded monitoring checks passed.
- Owner-reported manual browser acceptance: 38/38 checks across public/auth pages, all roles, themes, responsive layouts, access controls, and order/queue workflows. This is owner-reported manual evidence, not automated browser testing.

To run the isolated full regression, follow the destructive-test safeguards in [`AGENTS.md`](AGENTS.md) and use a fresh disposable `sqms_test_*` database plus an explicitly selected non-default loopback API. Never run destructive suites against development, production, or retained evidence databases.

The cloud-demo target and seeder checks are a separate focused suite, not part of the 61-suite consolidated runner. Its database scenario requires a freshly migrated, loopback-only `sqms_test_*` database selected through process-level `DATABASE_URL` and `SQMS_CLOUD_SEED_TEST_DATABASE_URL`; it never contacts hosted services. See [`docs/PORTFOLIO_DEPLOYMENT_READINESS.md`](docs/PORTFOLIO_DEPLOYMENT_READINESS.md#locally-verified-cloud-demo-initialization-tooling).

## Screenshots

Sanitized role and workflow captures are in [`artifacts/public/screenshots/`](artifacts/public/screenshots/):

- [Customer discovery, dark theme](artifacts/public/screenshots/customer-discovery-dark.png)
- [Customer order confirmation, light theme](artifacts/public/screenshots/customer-order-confirmation-light.png)
- [Staff kitchen orders, dark theme](artifacts/public/screenshots/staff-kitchen-orders-dark.png)

These captures use synthetic QA data. Browser chrome and local address bars were removed for publication. They are local QA captures; no hosted screenshot is included.

## Demo and deployment status

The hosted portfolio URLs are public, but no demo credentials are published. The owner reports that the backend started successfully, Upstash Redis connected and subscribed to Pub/Sub, `/health/ready` reported database and Redis connected, and eight manual hosted frontend integration checks passed for Customer registration, login, and dashboard loading. One synthetic Customer was created during that testing. Full hosted acceptance, seeded role workflows, capacity, recovery, and target-specific security verification remain pending. Stage 12.2 Prometheus/Grafana runtime verification remains deferred and unaccepted; it is optional for normal development. G18 and G19 remain unverified for production. See [`docs/PORTFOLIO_DEPLOYMENT_READINESS.md`](docs/PORTFOLIO_DEPLOYMENT_READINESS.md) for current deployment status, safe demo initialization, and remaining checks.

## Known limitations

- Free-tier services may sleep, restart, lose in-memory state, hit quotas, or be suspended; the proposed combination is suitable only for a clearly labeled portfolio demonstration after target-specific checks, not a live institutional canteen.
- Rate-limit capacity has not been validated against measured production traffic (G18 production work remains).
- Target-specific production security, backup/restore, and deployment verification remain blocked (G19).
- Stage 12.2 runtime dashboard verification is deferred; no monitoring acceptance is implied.
- A historical Stage 11.5 order-fingerprint incident remains unresolved with affected records preserved; see the [verification summary](docs/public/PROJECT_VERIFICATION_SUMMARY.md).

Monitoring configuration and dashboards are maintained in [`monitoring/`](monitoring/). Stage 12.2 runtime verification is deferred and unaccepted; see the [public monitoring status](docs/public/MONITORING_STATUS.md).
