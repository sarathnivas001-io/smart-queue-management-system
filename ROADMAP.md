# SQMS Roadmap and Historical Reconciliation

## Evidence policy

Historical handover claims, code observations, and current verification results are separate. The prior 48-suite/1,212-check full pass and isolated Gate 16 live result are preserved as historical baseline evidence. Current post-G09/G10/G18 results are in `VERIFICATION_GATES.md` and `PRE_MILESTONE_10_REPORT.md`.

## Reconstructed roadmap

| Milestone | Available scope | Status |
|---|---|---|
| 1–8 | Earlier backend development; individual titles/evidence unavailable | Historically reported complete subject to verification |
| 9 | Customer, staff and canteen-admin workflows through Stage 9.10.7 | Application exists; approved pre-M10 policy remediation is implemented locally. Current full regression and remaining gates are not all passing. |
| 10 | Super Admin Portal; scope in `MILESTONE_10.md` | **Development acceptance complete.** Stages 10.1–10.6, the 59-suite regression/build, Super Admin browser acceptance and the focused live cross-worker account-status check passed. G18/G19 production release blockers remain open. |

## Current checkpoint (2026-12-01)

Approved G09 order price/availability, G10 assignment revocation, G18 rate limiting, local G19 controls, and Milestone 10 Stages 10.1–10.6 are implemented and documented. The 59-suite regression passed (1,277 checks), the production build passed with the recorded large-bundle warning, Stage 10 browser acceptance passed against the isolated QA database, and the focused two-worker account-status assertion passed with observed Pub/Sub delivery. The earlier QA access/listener blocker was resolved for these checks. Milestone 10 development acceptance is **COMPLETE**. The G15 indeterminate-impact incident remains open with potentially affected records preserved; G18 workload capacity and G19 target-specific production verification remain **BLOCKED** for release. See `STAGE_10_7_REPORT.md` and `VERIFICATION_GATES.md`.

## Historical pre-Milestone 10 snapshot (superseded)

1. Operator review of the pre-existing port-8000 service/database; the previous API requests may have changed data, and no cleanup was attempted.
2. Restore authenticated browser access to isolated QA data; submit admin CRUD, validation, authorization and isolation cases; reverify customer/staff workflows and G09 conflict/reconfirmation.
3. Run the current two-worker harness and full regression against a user-approved isolated Redis-compatible listener; verify G10 revocation races and G18 shared limits/outage behavior.
4. Review G18 thresholds against measured peak-hour traffic.
5. Approve a G19 deployment target before target-specific TLS, backup/recovery, secret, capacity and security checks. No hosting/deployment is authorized.
6. Closure was committed locally as `4e1d484`; this is historical. Do not include generated output or private environment data in future commits, and do not perform remote Git operations.

## Milestone 11

Milestone 10 acceptance is complete, but no Milestone 11 objective or stage specification is present in the repository. Start M11 after its scope and acceptance criteria are documented; do not infer its product scope from the deferred G18/G19 production release blockers.
