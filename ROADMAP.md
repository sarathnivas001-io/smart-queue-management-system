# SQMS Roadmap and Historical Reconciliation

## Evidence policy

Historical handover claims, source observations, and current verification are tracked separately. The supplied 44-suite/1,144-check, 45-suite/1,196-check, and earlier 46-suite reports are historical. The final 2026-11-30 remediation run passed 48 suites and 1,212 checks; see PROGRESS.md.

## Reconstructed roadmap

| Milestone | Available scope | Status |
|---|---|---|
| 1–8 | Earlier backend development; individual titles/evidence unavailable | Historically reported complete subject to verification |
| 9 | Frontend and integrated workflows through Stage 9.10.7 | Browser-visible amount mismatch and admin menu service-method defect were fixed; paginated customer queue discovery now avoids expected 404 noise. Full isolated regression/build passed. Some browser policy criteria and product/deployment decisions remain open. |
| 10 | Super Admin Portal; staged scope in MILESTONE_10.md | Not started as feature work. A role-protected shell and static placeholder pre-exist. No implementation authorization. |

## Current checkpoint (2026-11-30)

The approved pre-M10 remediation corrected order confirmation amounts, admin menu counter loading, and customer queue context discovery; added dependency-free frontend regression checks; preserved replay metadata; and reconciled the OpenAPI route inventory. Final standard regression passed 48/48 suites (1,212 checks), and production build passed. Gate 16 passed its actual two-worker live harness on an isolated, persistence-disabled Memurai process. Gate 11 is partial because browser token expiry and admin CRUD submission remain untested. No Milestone 10 feature work has started. See PROGRESS.md, VERIFICATION_GATES.md, and PRE_MILESTONE_10_REPORT.md.
## Outstanding pre-Milestone 10 work

1. Complete any required browser token-expiry and administrator mutation checks.
2. Approve menu price/availability race semantics and verify them under concurrency.
3. Define/test live WebSocket assignment revocation behavior and its required window.
4. Define rate-limit policy and enforcement layer, then verify it.
5. Provide production deployment configuration and confirm CORS, TLS, database/Redis, and ticket fail-closed settings.
Historical Gate 11 and Gate 16 claims are retained as unverified history. The current register status is evidence-backed per VERIFICATION_GATES.md.
