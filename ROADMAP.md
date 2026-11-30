# SQMS Roadmap and Historical Reconciliation

## Evidence policy

Historical handover claims, source observations, and current verification are tracked separately. The supplied 44-suite/1,144-check and 45-suite/1,196-check historical reports have no recovered logs and remain unverified. A new current 45-suite/1,196-check result is documented in PROGRESS.md.

## Reconstructed roadmap

| Milestone | Available scope | Status |
|---|---|---|
| 1–8 | Earlier backend development; individual titles/evidence unavailable | Historically reported complete subject to verification |
| 9 | Frontend and integrated workflows through Stage 9.10.7 | Source exists; new backend regression baseline passes. Browser acceptance is partial and has a confirmed order-confirmation display defect. |
| 10 | Super Admin Portal; staged scope in MILESTONE_10.md | Not started as feature work. A role-protected shell and static placeholder pre-exist. No implementation authorization. |

## Current checkpoint (2026-11-30)

Local Git baseline created, 45/45 default regression suites passed on an isolated PostgreSQL DB, and the production frontend build passed. Customer browser acceptance exercised browse-to-order and protected-route/logout flows, but showed `NaN` in confirmation item price/line total. Browser Gate 11 remains partial. Redis multi-process Gate 16 remains blocked because Redis/Docker are unavailable. No application source changed. See PROGRESS.md, VERIFICATION_GATES.md, and PRE_MILESTONE_10_REPORT.md.

## Outstanding pre-Milestone 10 work

1. Obtain approval for a narrowly scoped confirmation display remediation, then rerun relevant tests and browser acceptance.
2. Complete staff/admin browser flows and the remaining Gate 11 checks where supported.
3. Provide isolated Redis and at least two API workers for Gate 16; keep blocked until verified.
4. Reconcile all API contract entries and callers.
5. Define and verify menu price/availability race behavior, rate limits, WebSocket revocation expectations, and production CORS/Redis policy.

Historical Gate 11 and Gate 16 claims are retained as unverified history. The current register status is evidence-backed per VERIFICATION_GATES.md.
