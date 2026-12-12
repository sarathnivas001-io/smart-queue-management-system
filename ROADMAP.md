# SQMS Roadmap and Historical Reconciliation

## Evidence policy

Historical handover claims, code observations, and current verification results are separate. The prior 48-suite/1,212-check full pass and isolated Gate 16 live result are preserved as historical baseline evidence. Current post-G09/G10/G18 results are in `VERIFICATION_GATES.md` and `PRE_MILESTONE_10_REPORT.md`.

## Reconstructed roadmap

| Milestone | Available scope | Status |
|---|---|---|
| 1–8 | Earlier backend development; individual titles/evidence unavailable | Historically reported complete subject to verification |
| 9 | Customer, staff and canteen-admin workflows through Stage 9.10.7 | Core customer, staff and canteen-admin workflows are implemented; see Stage 10/11 and verification records for accepted behavior. The full runner was not repeated after Stage 12.1 instrumentation. |
| 10 | Super Admin Portal; scope in `MILESTONE_10.md` | **Development acceptance complete.** Stages 10.1–10.6, the 59-suite regression/build, Super Admin browser acceptance and the focused live cross-worker account-status check passed. G18/G19 production release blockers remain open. |
| 11 | Performance validation; scope in `MILESTONE_11.md` | **COMPLETED — ACCEPTED WITH DOCUMENTED HISTORICAL-DATA INCIDENT AND PERFORMANCE LIMITATIONS** by owner acceptance in `MILESTONE_11_FINAL_REPORT.md`. Intermediate stage reports retain their contemporaneous limitations; the final report is the later overall disposition. |

## Historical checkpoint (2026-12-02; superseded by the current status below)

Approved G09 order price/availability, G10 assignment revocation, G18 rate limiting, local G19 controls, and Milestone 10 Stages 10.1–10.6 are implemented and documented. The 59-suite regression passed (1,277 checks), the production build passed with the recorded large-bundle warning, Stage 10 browser acceptance passed against the isolated QA database, and the focused two-worker account-status assertion passed with observed Pub/Sub delivery. The earlier QA access/listener blocker was resolved for these checks. Milestone 10 development acceptance is **COMPLETE**. The G15 indeterminate-impact incident remains open with potentially affected records preserved; G18 workload capacity and G19 target-specific production verification remain **BLOCKED** for release. See `STAGE_10_7_REPORT.md` and `VERIFICATION_GATES.md`.

Stage 11.2's closed-session contract, correctness scenarios, count reconciliation, resource monitoring, and final integrity checks are recorded in `STAGE_11_2_REPORT.md`. Under revised owner acceptance the stage is complete for correctness; the 500-user workload is deferred to Stage 11.5. The consolidated regression was not run because host RAM was below its safety gate. Do not claim the deferred tier passed or proceed to Stage 11.3/11.4.

## Historical pre-Milestone 10 snapshot (superseded)

1. Operator review of the pre-existing port-8000 service/database; the previous API requests may have changed data, and no cleanup was attempted.
2. Restore authenticated browser access to isolated QA data; submit admin CRUD, validation, authorization and isolation cases; reverify customer/staff workflows and G09 conflict/reconfirmation.
3. Run the current two-worker harness and full regression against a user-approved isolated Redis-compatible listener; verify G10 revocation races and G18 shared limits/outage behavior.
4. Review G18 thresholds against measured peak-hour traffic.
5. Approve a G19 deployment target before target-specific TLS, backup/recovery, secret, capacity and security checks. No hosting/deployment is authorized.
6. Closure was committed locally as `4e1d484`; this is historical. Do not include generated output or private environment data in future commits, and do not perform remote Git operations.

## Milestone 11

On 2026-12-02, Stage 11.1 was completed and approved. Stage 11.2 was separately authorized and partially executed: the sustained 500-user tier stopped on the host-memory safety guard; the closed-session `404` versus documented `409` discrepancy remains for review. See `STAGE_11_2_REPORT.md`. Stage 11.2 is not closed; Stage 11.3 and optimization remain unauthorized.

## Current roadmap status and dependency decision (2026-12-11)

### Completed work

- Milestones 9 and 10 deliver customer, staff, canteen-administrator, and Super Admin workflows: authentication and role controls; canteen/counter/category/menu management; staff assignments; service sessions; queue/token progression; customer ordering, tracking and history; and order fulfillment. Order pricing, item snapshots, idempotency, token allocation, and order persistence retain the documented server-side transactional protections.
- Milestone 10 development acceptance is complete. Milestone 11 is complete by project-owner acceptance, with its historical-data incident and performance limitations preserved in `MILESTONE_11_FINAL_REPORT.md`.
- The SQMS UI redesign, homepage, login/registration, themes and responsive layouts have owner-reported manual acceptance: 38/38 checks passed across the public pages and all four roles. Earlier pending entries are dated history and are superseded by `APPLICATION_ACCEPTANCE_REPORT.md`; no UI code was changed for closure.
- Stage 12.1 monitoring instrumentation, health checks and targeted verification are complete and accepted in `STAGE_12_1_REPORT.md`. Its report postdates the Milestone 11 final report, so that reports statement that no Milestone 12 work had started describes the earlier checkpoint; no broader M12 or later-stage scope is inferred.

### Monitoring status and dependency

- Stage 12.2 status is **Deferred — runtime verification pending due to environment limitations.** It is not passed or accepted. Static monitoring configuration and rules are retained; required Prometheus/Grafana runtime, five-dashboard/64-panel review, screenshot evidence and final runtime checks remain pending. The latest attempt is recorded in `monitoring/results/stage_12_2/resume_attempt_20261211_followup.json`.
- `STAGE_12_2_REPORT.md` is protected and unchanged (SHA-256 `18DE0B0F4F691FA8F36324D1D3341B882A52D74CD9DBAC6DF0BC3084D0D31138`). The original report and all configurations, dashboards, rules, scripts and verification evidence remain in place.
- Prometheus and Grafana are **not prerequisites for normal SQMS development, application use, or isolated core regression tests**. Only work that specifically validates the monitoring runtime, dashboards/alerts, or a deployment’s chosen monitoring setup depends on completing Stage 12.2. This deferral does not block independent core application work.
- No Stage 12.3 or Milestone 13 objective is documented. None is proposed or created here.

### Remaining work, grouped by priority

1. **Core application scope:** No post-Milestone-11 core feature or defect stage is documented. The next development task should be selected in an owner-approved brief with its acceptance criteria; this is a scope decision, not authorization to implement.
2. **Verification completed for the accepted application scope:** Current isolated regression passed 50/50 backend suites (1,238 pass markers), all 13 frontend scripts and the production build; Stage 12.1 expanded checks passed; owner-reported manual browser acceptance passed 38/38. Future code changes still require applicable isolated regression. Earlier Milestone 11 and Stage 11.4 records retain their dated scope and limitations; they are not rewritten by this final application acceptance.
3. **Production security/deployment gates:** G19 remains BLOCKED until a deployment target is approved and its HTTPS/TLS, secret/configuration handling, CORS/security headers, health/logging, backup and restore, capacity, and live security checks pass. Conditional Render conservative proxy handling is implemented and locally verified as of 2026-12-12, but no Render ingress/staging checks have run. G18 rate-limit capacity also needs workload-based review before release.
4. **Accepted data-risk disposition:** The Stage 11.5 original-order fingerprint mismatch remains unrecovered; the owner accepted the incident with the evidence and affected records preserved. No restoration or record cleanup is authorized by this roadmap decision.
5. **Deferred monitoring acceptance:** Resume Stage 12.2 only in a suitable environment with stable memory headroom and the authorized bounded lifecycle. Do not require this for independent application development.
6. **Optional performance characterization:** Larger 750/1,000-user and campus-spike tests, broader WebSocket scale/event-latency and slow-consumer cases, Redis recovery, and production-capacity claims remain unmeasured. Milestone 11 was accepted with these limitations; these are not new mandatory development stages.

`PROJECT_CONTEXT.md`, intermediate stage reports and dated attempt records contain historical snapshots. Their original evidence is retained; where a later owner-approved final report or this dated decision supersedes a status, use the later record and preserve the earlier limitation details.

## Final application acceptance and development closure (2026-12-11)

- The owner reports final manual browser acceptance of **38/38 checks**: public/auth 5/5, Super Admin 5/5, Canteen Admin 6/6, Customer 8/8, Staff 7/7 and final workflow/theme/responsive/access checks 7/7. This is recorded as owner-reported manual evidence, not agent-run browser automation. See `APPLICATION_ACCEPTANCE_REPORT.md` and `artifacts/ui-redesign/verification-matrix.md`.
- Automated application evidence is consolidated at 50/50 backend suites, 1,238 pass markers, 0 failures/blocked; 13/13 separately executed frontend scripts; production build; Stage 12.1 expanded metrics checks; and zero orphan-reference integrity results. The current 61-suite standard runner includes 9 frontend scripts; the remaining 4 from the 13-script inventory are separate.
- The temporary manual-QA setup incident is preserved and documented. Exact synthetic fixture rows briefly written to `sqms_local` by an environment-override ordering error were verified and removed; subsequent read-only check found none of those rows. Safe target-validation helpers and six focused tests were added. PostgreSQL/Memurai were preserved. The task-owned ports 18119 and 3002 are closed; the pre-existing 3000 listener remains untouched. Manual QA DB remains temporarily retained.
- Current functional development and accepted UI work are closed for the tested scope. No new post-Milestone-11 feature stage is documented. Production readiness is not claimed: G18 has development-behavior evidence only and requires workload-based capacity validation; G19 remains BLOCKED until a deployment target is chosen and its target-specific criteria pass. The historical Stage 11.5 order fingerprint mismatch remains unresolved and preserved.
- Stage 12.2 remains deferred and unaccepted. Its protected report SHA-256 is unchanged. No Stage 12.3/Milestone 13 work or deployment was started.
