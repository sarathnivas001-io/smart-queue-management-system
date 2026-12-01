# SQMS Roadmap and Historical Reconciliation

## Evidence policy

Historical handover claims, code observations, and current verification results are separate. The prior 48-suite/1,212-check full pass and isolated Gate 16 live result are preserved as historical baseline evidence. Current post-G09/G10/G18 results are in `VERIFICATION_GATES.md` and `PRE_MILESTONE_10_REPORT.md`.

## Reconstructed roadmap

| Milestone | Available scope | Status |
|---|---|---|
| 1–8 | Earlier backend development; individual titles/evidence unavailable | Historically reported complete subject to verification |
| 9 | Customer, staff and canteen-admin workflows through Stage 9.10.7 | Application exists; approved pre-M10 policy remediation is implemented locally. Current full regression and remaining gates are not all passing. |
| 10 | Super Admin Portal; scope in `MILESTONE_10.md` | **In progress; Stage 10.7 partial.** Stages 10.1–10.6 are implemented and committed. The 59-suite regression and production build passed, but Stage 10 Super Admin browser acceptance and the new live cross-worker account-status socket check remain unverified. |

## Current checkpoint (2026-12-01)

Approved G09 order price/availability, G10 assignment revocation, G18 rate limiting, local G19 controls, and Milestone 10 Stages 10.1–10.6 are implemented and documented. At checkpoint `b7d8a33`, the isolated 59-suite regression passed (1,277 checks) and the production build passed with the recorded large-bundle warning. Stage 10.7 acceptance remains partial. In the 2026-12-01 continuation attempt, the retained QA DB connection timed out and no Redis-compatible listener or task API/frontend was available, so the new browser and account-status socket checks were not run. The earlier G15 indeterminate-impact incident remains open; all potentially affected records remain preserved. Overall development acceptance is **PARTIAL** and production readiness remains **BLOCKED**. See `STAGE_10_7_REPORT.md` and `VERIFICATION_GATES.md`.

## Historical pre-Milestone 10 snapshot (superseded)

1. Operator review of the pre-existing port-8000 service/database; the previous API requests may have changed data, and no cleanup was attempted.
2. Restore authenticated browser access to isolated QA data; submit admin CRUD, validation, authorization and isolation cases; reverify customer/staff workflows and G09 conflict/reconfirmation.
3. Run the current two-worker harness and full regression against a user-approved isolated Redis-compatible listener; verify G10 revocation races and G18 shared limits/outage behavior.
4. Review G18 thresholds against measured peak-hour traffic.
5. Approve a G19 deployment target before target-specific TLS, backup/recovery, secret, capacity and security checks. No hosting/deployment is authorized.
6. Closure was committed locally as `4e1d484`; this is historical. Do not include generated output or private environment data in future commits, and do not perform remote Git operations.

## Milestone 11

No Milestone 11 stage specification is present in the repository. Do not start it until Milestone 10 acceptance is complete and a documented scope is available.
