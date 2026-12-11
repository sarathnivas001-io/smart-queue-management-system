"""Rate-limit-compliant sustained customer ordering for Stage 11.2."""

from __future__ import annotations

import itertools
import csv
import json
import os
import sys
import time
import threading
import uuid
from datetime import datetime, timezone
from collections import Counter
from pathlib import Path

from locust import HttpUser, constant, events, task

PERF_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PERF_ROOT))
from scenarios.common import SourceBoundAdapter
from config import load_fixtures

FIXTURES = load_fixtures()
TOKEN_FILE = Path(os.environ["SQMS_PERF_TOKEN_FILE"])
TOKENS = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
RESULTS = Path(os.environ["SQMS_PERF_RESULTS_DIR"])
RUN_NAME = os.environ.get("SQMS_PERF_RUN_NAME", "stage11_2-sustained")
RAMP_SECONDS = int(os.environ.get("SQMS_PERF_RAMPUP_SECONDS", "0"))
TARGET_USERS = int(os.environ.get("SQMS_PERF_TARGET_USERS", "0"))
USER_OFFSET = int(os.environ.get("SQMS_PERF_USER_OFFSET", "0"))
CUSTOMERS = FIXTURES["users"]["customer"]
COUNTERS = [FIXTURES["stage_11_2"]["counters"][f"multi-counter-{i}"] for i in range(1, 5)]
_identity_cursor = itertools.count()
_status_counts: Counter[str] = Counter()
_committed = 0
_replays = 0
_rate_limited = 0
_unexpected = 0
_active_users = 0
_peak_users = 0
_started = None
_ramp_completed = None
_first_dispatch = None
_last_completion = None
_lifecycle_path = Path(os.environ.get("SQMS_PERF_LIFECYCLE_FILE", str(RESULTS / f"{RUN_NAME}-lifecycle.jsonl")))
_lifecycle_lock = threading.Lock()
_stopping = None


def _lifecycle(event: dict) -> None:
    """Append bounded, body-free request lifecycle evidence as each request finishes."""
    event["timestamp_utc"] = datetime.now(timezone.utc).isoformat()
    with _lifecycle_lock:
        _lifecycle_path.parent.mkdir(parents=True, exist_ok=True)
        with _lifecycle_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, separators=(",", ":")) + "\n")
            handle.flush()


@events.test_start.add_listener
def on_test_start(environment, **kwargs):
    global _started
    _started = time.perf_counter()
    _lifecycle({"event": "test_start", "monotonic_ns": time.monotonic_ns(),
                "target_users": TARGET_USERS, "configured_ramp_seconds": RAMP_SECONDS})


@events.test_stopping.add_listener
def on_test_stopping(environment, **kwargs):
    global _stopping
    _stopping = time.perf_counter()
    _lifecycle({"event": "test_stopping", "monotonic_ns": time.monotonic_ns(),
                "locust_requests": environment.runner.stats.total.num_requests,
                "locust_failures": environment.runner.stats.total.num_failures})


class SustainedOrderUser(HttpUser):
    wait_time = constant(61.0)

    def on_start(self):
        global _active_users, _peak_users, _ramp_completed
        self.index = USER_OFFSET + next(_identity_cursor)
        if self.index >= len(CUSTOMERS):
            self.environment.runner.quit()
            return
        self.fixture = CUSTOMERS[self.index]
        token = TOKENS.get(str(self.fixture["id"]))
        if not token:
            self.environment.runner.quit()
            return
        source = f"127.0.0.{2 + (self.index % 253)}"
        self.client.mount("http://", SourceBoundAdapter(source))
        self.client.headers.update({"Authorization": f"Bearer {token}"})
        self.counter = COUNTERS[self.index % len(COUNTERS)]
        _active_users += 1
        _peak_users = max(_peak_users, _active_users)
        if TARGET_USERS and _active_users >= TARGET_USERS and _ramp_completed is None:
            _ramp_completed = time.perf_counter()
            _lifecycle({"event": "users_ramped", "monotonic_ns": time.monotonic_ns(),
                        "active_users": _active_users})

    def on_stop(self):
        global _active_users
        _active_users = max(0, _active_users - 1)

    @task
    def place_one_order(self):
        global _committed, _replays, _rate_limited, _unexpected, _first_dispatch, _last_completion
        now = time.perf_counter()
        if _first_dispatch is None:
            _first_dispatch = now
        key = f"s112-sustained-{RUN_NAME}-{self.fixture['id']}-{time.time_ns()}"
        path = (f"/api/v1/canteens/{FIXTURES['canteen_id']}/counters/{self.counter['id']}"
                f"/sessions/{self.counter['session_id']}/orders")
        payload = {"items": [{"menu_item_id": self.counter["item_id"], "quantity": 1,
                               "confirmed_unit_price": self.counter["price"]}]}
        request_id = uuid.uuid4().hex
        started_ns = time.monotonic_ns()
        _lifecycle({"event": "request_started", "request_id": request_id,
                    "monotonic_ns": started_ns, "user_id": self.fixture["id"],
                    "counter_id": self.counter["id"], "session_id": self.counter["session_id"],
                    "source_ip": f"127.0.0.{2 + (self.index % 253)}", "idempotency_key": key})
        try:
            with self.client.post(path, json=payload, headers={"Idempotency-Key": key},
                                  name="POST order create (sustained)", catch_response=True) as response:
                _status_counts[str(response.status_code)] += 1
                if response.status_code == 201:
                    _committed += 1
                    response.success()
                elif response.status_code == 200:
                    _replays += 1
                    response.success()
                elif response.status_code == 429:
                    _rate_limited += 1
                    response.success()
                    self.environment.runner.quit()
                else:
                    _unexpected += 1
                    response.failure(f"unexpected HTTP {response.status_code}")
                    self.environment.runner.quit()
                _lifecycle({"event": "response_received", "request_id": request_id,
                            "monotonic_ns": time.monotonic_ns(), "status": response.status_code,
                            "elapsed_ms": round(response.elapsed.total_seconds() * 1000, 3)})
        except Exception as exc:
            _unexpected += 1
            _lifecycle({"event": "transport_error", "request_id": request_id,
                        "monotonic_ns": time.monotonic_ns(), "error_type": type(exc).__name__})
            self.environment.runner.quit()
        _last_completion = time.perf_counter()


@events.test_stop.add_listener
def on_test_stop(environment, **kwargs):
    stopped = time.perf_counter()
    active_stopped = _stopping or stopped
    duration = max(0.001, stopped - _started) if _started else 0.001
    actual_ramp = max(0.0, _ramp_completed - _started) if _ramp_completed and _started else None
    result = {
        "run_name": RUN_NAME,
        "actual_duration_seconds": round(duration, 3),
        "configured_ramp_up_seconds": RAMP_SECONDS,
        "actual_ramp_up_seconds": round(actual_ramp, 3) if actual_ramp is not None else None,
        "actual_steady_state_seconds": round(max(0, active_stopped - _ramp_completed), 3) if _ramp_completed else 0,
        "cooldown_seconds": round(max(0, stopped - active_stopped), 3),
        "peak_concurrent_users": _peak_users,
        "committed_orders": _committed,
        "committed_orders_per_second": round(_committed / duration, 4),
        "replay_responses": _replays,
        "http_429_rate_limit_responses": _rate_limited,
        "unexpected_http_responses": _unexpected,
        "http_status_distribution": dict(_status_counts),
        "first_order_dispatch_after_start_seconds": round(_first_dispatch - _started, 3) if _first_dispatch else None,
        "last_order_completion_after_start_seconds": round(_last_completion - _started, 3) if _last_completion else None,
        "locust_total_requests": environment.runner.stats.total.num_requests,
        "locust_failures": environment.runner.stats.total.num_failures,
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{RUN_NAME}-order-summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    final_stats_path = RESULTS / f"{RUN_NAME}-locust-final-stats.csv"
    with final_stats_path.open("w", newline="", encoding="utf-8") as handle:
        fields = ["name", "method", "num_requests", "num_failures", "avg_response_time",
                  "p50_response_time", "p95_response_time", "p99_response_time", "min_response_time",
                  "max_response_time", "total_content_length", "requests_per_second", "failures_per_second"]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        entries = sorted(environment.runner.stats.entries.items(), key=lambda item: (item[0][0], item[0][1] or ""))
        for (name, method), entry in [*entries, (("Aggregated", ""), environment.runner.stats.total)]:
            writer.writerow({"name": name, "method": method or "", "num_requests": entry.num_requests,
                "num_failures": entry.num_failures, "avg_response_time": entry.avg_response_time,
                "p50_response_time": entry.get_response_time_percentile(.50),
                "p95_response_time": entry.get_response_time_percentile(.95),
                "p99_response_time": entry.get_response_time_percentile(.99),
                "min_response_time": entry.min_response_time, "max_response_time": entry.max_response_time,
                "total_content_length": entry.total_content_length,
                "requests_per_second": entry.current_rps, "failures_per_second": entry.current_fail_per_sec})
    _lifecycle({"event": "test_stop", "monotonic_ns": time.monotonic_ns(), **result})
