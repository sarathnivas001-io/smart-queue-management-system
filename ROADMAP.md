# SQMS Roadmap and Historical Reconciliation

## Evidence policy

Historical handover claims, source observations, and current verification are tracked separately. The supplied 44-suite/1,144-check and 45-suite/1,196-check historical reports have no recovered logs and remain unverified. The current remediation run is documented in PROGRESS.md; it passed 46 suites and 1,202 checks.

## Reconstructed roadmap

| Milestone | Available scope | Status |
|---|---|---|
| 1–8 | Earlier backend development; individual titles/evidence unavailable | Historically reported complete subject to verification |
| 9 | Frontend and integrated workflows through Stage 9.10.7 | Source exists; new backend regression baseline passes. Browser acceptance is partial and has a confirmed order-confirmation display defect. |
| 10 | Super Admin Portal; staged scope in MILESTONE_10.md | Not started as feature work. A role-protected shell and static placeholder pre-exist. No implementation authorization. |

## Current checkpoint (2026-11-30)

The approved pre-M10 remediation fixed order-confirmation item field mapping, added frontend regression checks, exposed idempotent replay metadata in the response schema, and reconciled relevant order API contracts. Final default regression passed 46/46 suites (1,202 checks); production build passed. Gate 11 remains partial because post-fix browser verification could not run. Gate 16 remains blocked because an isolated Redis listener was not available; its former unconditional-PASS placeholder was replaced with a guarded real integration harness. No Milestone 10 feature work has started. See PROGRESS.md, VERIFICATION_GATES.md, and PRE_MILESTONE_10_REPORT.md.
## Outstanding pre-Milestone 10 work

1. Retest customer order confirmation in an interactive browser and complete staff/admin, responsive, session expiry, console and live reconnect checks.
2. Start a dedicated persistence-disabled loopback Redis listener on a non-default port and run the guarded two-worker suite; verify revocation/reconnect/failure behavior.
3. Complete the broader API contract audit.
4. Define and verify menu price/availability race behavior, rate limits, WebSocket revocation expectations, and production CORS/Redis policy.
Historical Gate 11 and Gate 16 claims are retained as unverified history. The current register status is evidence-backed per VERIFICATION_GATES.md.
