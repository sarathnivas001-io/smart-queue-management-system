# SQMS Roadmap and Historical Reconciliation

## Evidence policy

Historical handover claims, code observations, and current verification results are separate. The prior 48-suite/1,212-check full pass and isolated Gate 16 live result are preserved as historical baseline evidence. Current post-G09/G10/G18 results are in `VERIFICATION_GATES.md` and `PRE_MILESTONE_10_REPORT.md`.

## Reconstructed roadmap

| Milestone | Available scope | Status |
|---|---|---|
| 1–8 | Earlier backend development; individual titles/evidence unavailable | Historically reported complete subject to verification |
| 9 | Customer, staff and canteen-admin workflows through Stage 9.10.7 | Application exists; approved pre-M10 policy remediation is implemented locally. Current full regression and remaining gates are not all passing. |
| 10 | Super Admin Portal; draft scope in `MILESTONE_10.md` | **Not started.** A role-protected shell with static placeholder pages pre-exists. No Milestone 10 implementation authorization has been exercised. |

## Current checkpoint (2026-12-01)

Approved G09 order price/availability, G10 assignment revocation, G18 rate limiting, and local G19 controls have been implemented in the worktree and documented. Standard runner safety now requires an explicitly named test database and non-default loopback API. Current full run: 47/50 suites, 1,207 pass checks, 12 failures concentrated in three Redis-dependent event suites. Build passes with known large bundle warning. Current Redis live harness was skipped per user's instruction; browser access was unavailable. There is also an unresolved earlier test request to a pre-existing API on port 8000 with unknown database target. Overall readiness is **NOT READY**. See current report/gates.

## Remaining pre-Milestone 10 work

1. Operator review of the pre-existing port-8000 service/database; the previous API requests may have changed data, and no cleanup was attempted.
2. Restore authenticated browser access to isolated QA data; submit admin CRUD, validation, authorization and isolation cases; reverify customer/staff workflows and G09 conflict/reconfirmation.
3. Run the current two-worker harness and full regression against a user-approved isolated Redis-compatible listener; verify G10 revocation races and G18 shared limits/outage behavior.
4. Review G18 thresholds against measured peak-hour traffic.
5. Approve a G19 deployment target before target-specific TLS, backup/recovery, secret, capacity and security checks. No hosting/deployment is authorized.
6. Closure is committed locally as `4e1d484`; do not include generated output or private environment data in future commits, and do not perform remote Git operations.
