import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

ORIGINAL_22_SUITES = [
    ("backend/test_db_connection.py", "python"),
    ("backend/test_stage1_security.py", "python"),
    ("backend/test_stage2_auth.py", "python"),
    ("backend/test_stage3_deps.py", "python"),
    ("backend/test_stage4_router.py", "python"),
    ("backend/test_stage5_canteen.py", "python"),
    ("backend/test_stage5_menu.py", "python"),
    ("backend/test_stage5_staff.py", "python"),
    ("backend/test_stage6_sessions.py", "python"),
    ("backend/test_stage6_queue.py", "python"),
    ("backend/test_stage6_queue_status.py", "python"),
    ("backend/test_stage6_integration.py", "python"),
    ("backend/test_stage7_order_schemas.py", "python"),
    ("backend/test_stage7_order_creation.py", "python"),
    ("backend/test_stage7_order_idempotency.py", "python"),
    ("backend/test_stage7_order_retrieval.py", "python"),
    ("backend/test_stage7_order_lifecycle.py", "python"),
    ("backend/test_stage8_websocket.py", "python"),
    ("backend/test_stage8_customer_events.py", "python"),
    ("backend/test_stage8_staff_events.py", "python"),
    ("backend/test_stage8_redis_broadcast.py", "python"),
    ("backend/test_stage8_reliability.py", "python"),
]

STAGE9_PRIOR_SUITES = [
    ("backend/test_stage9_9_gap_closure.py", "python"),
    ("backend/test_stage9_9_staff_flow.py", "python"),
    ("backend/test_stage9_10_admin_flow.py", "python"),
    ("backend/test_stage9_10_deactivation_lifecycle.py", "python"),
    ("backend/test_stage9_10_counter_management.py", "python"),
    ("backend/test_stage9_10_assignment_scope.py", "python"),
    ("backend/test_stage9_10_staff_candidates.py", "python"),
    ("backend/test_stage9_10_staff_management.py", "python"),
    ("backend/test_stage9_10_staff_permission_lifecycle.py", "python"),
    ("backend/test_stage9_10_category_management.py", "python"),
    ("backend/test_stage9_10_menu_management.py", "python"),
    ("backend/test_stage9_10_menu_customer_integration.py", "python"),
    ("backend/test_stage9_10_session_management.py", "python"),
    ("backend/test_stage9_10_session_concurrency.py", "python"),
    ("backend/test_stage9_10_session_customer_staff_integration.py", "python"),
    ("backend/test_stage9_10_pagination.py", "python"),
]

STAGE9_10_7_SUITES = [
    ("backend/test_stage9_10_full_workflow.py", "python"),
    ("backend/test_stage9_10_security_matrix.py", "python"),
    ("backend/test_stage9_10_admin_mutation_concurrency.py", "python"),
    ("backend/test_stage9_10_order_mutation_integrity.py", "python"),
    ("backend/test_stage9_10_websocket_security.py", "python"),
    ("backend/test_stage9_10_cart_revalidation_pagination.py", "python"),
    ("backend/test_stage10_rate_limit_policy.py", "python"),
    ("backend/test_super_admin_dashboard.py", "python"),
    ("backend/test_super_admin_canteen_lifecycle.py", "python"),
    ("backend/test_super_admin_role_governance.py", "python"),
    ("backend/test_super_admin_assignment_governance.py", "python"),
    ("backend/test_super_admin_global_users.py", "python"),
]

FRONTEND_SUITES = [
    ("frontend/test_pagination_utils.mjs", "node"),
    ("frontend/test_order_item_amounts.mjs", "node"),
    ("frontend/test_admin_menu_management_contract.mjs", "node"),
    ("frontend/test_order_tracking_session_lookup.mjs", "node"),
    ("frontend/test_order_price_confirmation.mjs", "node"),
    ("frontend/test_super_admin_dashboard_contract.mjs", "node"),
    ("frontend/test_super_admin_canteen_contract.mjs", "node"),
    ("frontend/test_super_admin_assignment_contract.mjs", "node"),
    ("frontend/test_super_admin_user_management_contract.mjs", "node"),
]

INFRASTRUCTURE_OPTIONAL_SUITES = [
    ("backend/test_stage8_multi_worker_processes.py", "python"),
]

DATABASE_CONFIGURATION_SUITES = [
    ("backend/test_database_config.py", "python"),
]

PROXY_SECURITY_SUITES = [
    ("backend/test_proxy_security.py", "python"),
]


def count_checks(output: str):
    # Counts [PASS] and [FAIL] indicators in the test output
    passes = len(re.findall(r"\[PASS\]", output))
    fails = len(re.findall(r"\[FAIL\]", output))
    # Some older tests might have "PASSED" or "assert" count
    return passes, fails


def main():
    # Keep captured child output portable on Windows, where the active console
    # code page may not represent application text such as currency symbols.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="SQMS Consolidated Regression Test Runner")
    parser.add_argument("--original-only", action="store_true", help="Run only the original 22 regression suites")
    parser.add_argument("--include-infra", action="store_true", help="Include optional standalone Redis multi-worker test")
    args = parser.parse_args()

    # Several legacy suites create/drop isolated schemas through DATABASE_URL.
    # Fail before running anything unless the effective URL names a test-only DB.
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        env_file = Path("backend/.env")
        if env_file.exists():
            for line in env_file.read_text(encoding="utf-8").splitlines():
                if line.startswith("DATABASE_URL="):
                    database_url = line.partition("=")[2].strip().strip("\"'")
                    break
    database_name = urlparse(database_url or "").path.lstrip("/").split("/", 1)[0]
    if not database_name.startswith("sqms_test_"):
        print("[BLOCKED] Regression runner requires DATABASE_URL to target a sqms_test_* database.")
        sys.exit(2)
    api_url = os.environ.get("SQMS_TEST_API_BASE")
    parsed_api = urlparse(api_url or "")
    if (
        not api_url
        or parsed_api.scheme != "http"
        or parsed_api.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed_api.port in (None, 8000)
        or parsed_api.username
        or parsed_api.password
        or parsed_api.query
        or parsed_api.fragment
        or parsed_api.path.rstrip("/") != "/api/v1"
    ):
        print("[BLOCKED] Regression runner requires a credential-free loopback SQMS_TEST_API_BASE on a non-default port, ending in exactly /api/v1.")
        sys.exit(2)

    if args.original_only:
        test_groups = [("Original 22 Regression Suites", ORIGINAL_22_SUITES)]
    else:
        test_groups = [
            ("Database Configuration Unit Suites", DATABASE_CONFIGURATION_SUITES),
            ("Proxy and WebSocket Origin Security Suites", PROXY_SECURITY_SUITES),
            ("Original 22 Regression Suites", ORIGINAL_22_SUITES),
            ("Stage 9.9 & 9.10 Prior Suites", STAGE9_PRIOR_SUITES),
            ("Stage 9.10.7 Integration & Security Suites", STAGE9_10_7_SUITES),
            ("Frontend Unit & Pagination Suites", FRONTEND_SUITES),
        ]
        if args.include_infra:
            test_groups.append(("Standalone Multi-Worker Infrastructure Checks", INFRASTRUCTURE_OPTIONAL_SUITES))

    results = []
    all_ok = True
    total_checks_passed = 0
    total_checks_failed = 0
    t_start = time.time()

    print("=" * 80)
    print("SQMS CONSOLIDATED REGRESSION EXECUTION")
    print("=" * 80)

    for group_name, suite_list in test_groups:
        print(f"\n--- {group_name} ({len(suite_list)} suites) ---")
        for tf, runner in suite_list:
            print(f"Running {tf}...", end=" ", flush=True)
            t0 = time.time()
            if runner == "node":
                cmd = ["node", tf]
            else:
                cmd = [sys.executable, "-u", tf]

            try:
                child_env = os.environ.copy()
                child_env["PYTHONIOENCODING"] = "utf-8"
                res = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=child_env,
                    timeout=180,
                )
            except subprocess.TimeoutExpired as exc:
                stdout = exc.stdout or ""
                stderr = exc.stderr or ""
                if isinstance(stdout, bytes):
                    stdout = stdout.decode(errors="replace")
                if isinstance(stderr, bytes):
                    stderr = stderr.decode(errors="replace")
                output = stdout + stderr
                print("[FAIL] (timeout after 180s)")
                print("Output before timeout:\n", output[-800:] if output else "(empty)")
                results.append((tf, "FAIL", 180.0, 124, 0, 1))
                total_checks_failed += 1
                all_ok = False
                continue
            dt = time.time() - t0
            output = (res.stdout or "") + (res.stderr or "")
            c_pass, c_fail = count_checks(output)
            total_checks_passed += c_pass
            total_checks_failed += c_fail

            if res.returncode == 0:
                print(f"[PASS] ({dt:.1f}s | {c_pass} checks)")
                results.append((tf, "PASS", dt, res.returncode, c_pass, c_fail))
            else:
                print(f"[FAIL] ({dt:.1f}s | exit={res.returncode})")
                print("STDOUT:\n", res.stdout[-800:] if res.stdout else "(empty)")
                print("STDERR:\n", res.stderr[-800:] if res.stderr else "(empty)")
                results.append((tf, "FAIL", dt, res.returncode, c_pass, c_fail))
                all_ok = False

    total_time = time.time() - t_start
    total_suites = len(results)
    passed_suites = sum(1 for _, s, _, _, _, _ in results if s == "PASS")
    failed_suites = total_suites - passed_suites

    print("\n" + "=" * 80)
    print("CONSOLIDATED REGRESSION SUMMARY")
    print("=" * 80)
    print(f"Total Suites Executed:    {total_suites}")
    print(f"Suites Passed:            {passed_suites}/{total_suites}")
    print(f"Suites Failed:            {failed_suites}/{total_suites}")
    print(f"Total Individual Checks:  {total_checks_passed} passed, {total_checks_failed} failed")
    print(f"Total Execution Time:     {total_time:.1f}s")
    print("=" * 80)

    if not all_ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
