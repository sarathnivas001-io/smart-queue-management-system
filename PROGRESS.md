# SQMS Progress Record

**Record date:** 2026-12-01 (Asia/Kolkata)

**Authority:** Current pre-Milestone 10 checkpoint; see `VERIFICATION_GATES.md` and `PRE_MILESTONE_10_REPORT.md` for evidence and limitations.

## Current checkpoint

- Development remains at Milestone 9, Stage 9.10.7. Pre-M10 policy remediation is implemented locally; Milestone 10 feature work has not started.
- Starting checkpoint for this verification closure was `e9945a6` (`Record pre-M10 closure checkpoint`). This closure is being recorded locally; no remote operation was performed.
- G09 checkout now sends customer-confirmed unit prices, rejects changed prices or unavailable items with structured 409 responses, locks menu/category rows in deterministic ID order, and preserves one-transaction token/order/item snapshot creation and idempotent replay.
- G10 assignment changes publish post-commit invalidation; local/cross-worker handlers close user sockets; staff event delivery and reconnect check database assignment scope.
- G18 adds shared Redis sliding-window limits and the approved defaults, 429/Retry-After, fail-closed HTTP 503, trusted-proxy identity handling, hashed Redis key components, WebSocket refusal, and allowance for same-key order retries. Token refresh remains dormant because no route exists.
- API contract and regression safety checks now reflect the current implementation. The standard runner contains 50 suites (45 backend and 5 frontend); all API suites require an explicit credential-free loopback URL on a non-default port and test-named database.
- `AGENTS.md` now requires task-scoped inspection, reuse of unchanged verified context, targeted tests per change, full suites only at closure/significant integration/explicit request, relevant browser/live Redis verification, bounded commands, and concise milestone documentation. Security and acceptance criteria remain mandatory.

## Verification completed in this closure

- Final `python backend/run_all_tests.py`: **50/50 suites, 1,233 checks passed, 0 failed**, exit 0, 229.0 seconds. It used `sqms_test_codex_20261130`, owned loopback API `127.0.0.1:18101`, process-scoped UTF-8 and disabled rate limiting only on that single-worker API. The API was health-checked and stopped afterward.
- The prior full attempt had 49/50 suites and zero failed assertions; the menu/customer integration suite hit CP1252 while printing a passing rupee assertion. The UTF-8 rerun passed it. No product source correction was needed for that issue.
- Current Gate 16 live two-worker harness: **19 assertions passed**, exit 0, against persistence-disabled loopback Memurai `127.0.0.1:16437`, Redis DB14, and the isolated test DB. Covered cross-worker delivery/isolation, reconnect/reconciliation, ticket replay and invalidity, assignment revocation/reconnect/scope, and shared login/read/admin 429 with Retry-After. The installed Memurai service was not changed.
- Targeted checks: G09 order creation 19/19, idempotency 21/21, cart revalidation 17/17; G10 permission lifecycle 44/44; G18 deterministic policy 7/7. The full run also includes each.
- Two Gate 16 harness-only defects were fixed: an inactive or previously rate-limited fixture had been reused for quota tests, and Retry-After header lookup assumed casing preserved by urllib. Both defects now have live passing evidence; application source was not changed in this task.
- Production frontend build was not rerun because this checkpoint changed only Python test files and project records; the prior approved build remains applicable to unchanged frontend files.
- Browser inventory reports the access host unavailable; Brave has only a New Tab. Browser-based customer/staff acceptance and administrator CRUD submissions could not be performed.

## Data-safety finding

Before the runner guard was added, an earlier regression attempt sent HTTP test requests to a pre-existing API at `127.0.0.1:8000`. Read-only recovery identified 22 historical test scripts with that hard-coded API base, covering user, canteen, counter, staff, category, menu, session and order workflows. The evidence does not establish which scripts/requests completed, the request bodies or fixture IDs, or the service database. Port 8000 has no listener now and process/history metadata could not be read. No further requests, cleanup, reset or data change was made. G15 remains partial; the operator must identify the service/database and review likely fixtures read-only. Do not assume the development DB was untouched.

## Remaining mandatory prerequisites

1. G06/G11 browser acceptance: restore browser access and authenticated isolated QA sessions; submit customer/staff workflows, corrected order amounts and price reconfirmation, and administrator CRUD/validation/authorization/resource-isolation mutations.
2. G15: operator identifies the former port-8000 service/database from configuration, logs or backup and performs a read-only review of potentially affected test fixtures. No cleanup is authorized by this finding.
3. G09: complete remaining deterministic availability/category-change interleavings and browser confirmation after the final UI behavior.
4. G18: assess the configured limits against measured peak-hour workload. Missing inputs: active users, request rates, canteen order bursts, NAT sharing, retry/reconnect patterns, admin bulk operations, worker count, and Redis capacity/latency. Live shared worker quotas passed; live Redis-outage behavior remains unverified (deterministic fail-closed tests pass). Token refresh limit is configured but dormant because no route exists.
5. G19 remains blocked until a deployment target and target-specific actions are approved. Do not repeat the provider-independent preparation or perform public deployment.

## Readiness

**NOT READY** for Milestone 10. The full standard regression and live Gate 16 verification now pass. Browser acceptance, the G15 data-target review, remaining G09 concurrency/browser evidence, G18 workload assessment and G19 target approval remain open. No Milestone 10 implementation has started. No remote Git operations were performed.
