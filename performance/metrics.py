"""Small Locust-side counters and resource samples for each run."""

from __future__ import annotations

import json
import os
import threading
import time
from collections import defaultdict
from pathlib import Path

from locust import events


class RunMetrics:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.spawned = defaultdict(int)
        self.active = defaultdict(int)
        self.peak_by_role = defaultdict(int)
        self.committed_orders = 0
        self.expected_conflicts = 0
        self.started_at = None
        self.monitor = None

    def start_user(self, role: str) -> None:
        with self.lock:
            self.spawned[role] += 1
            self.active[role] += 1
            self.peak_by_role[role] = max(self.peak_by_role[role], self.active[role])

    def stop_user(self, role: str) -> None:
        with self.lock:
            self.active[role] = max(0, self.active[role] - 1)

    def order_committed(self) -> None:
        with self.lock:
            self.committed_orders += 1

    def conflict_expected(self) -> None:
        with self.lock:
            self.expected_conflicts += 1


class ResourceMonitor:
    def __init__(self) -> None:
        self.stop_event = threading.Event()
        self.samples: list[dict] = []
        self.thread = None

    def start(self) -> None:
        try:
            import psutil
        except ImportError:
            return
        self.psutil = psutil
        self.thread = threading.Thread(target=self._sample_loop, name="sqms-perf-resource-monitor", daemon=True)
        self.thread.start()

    def _sample_loop(self) -> None:
        psutil = self.psutil
        api_pid = int(os.environ.get("SQMS_PERF_API_PID", "0") or 0)
        while not self.stop_event.wait(1.0):
            sample = {"host_cpu_percent": psutil.cpu_percent(None), "host_memory_percent": psutil.virtual_memory().percent}
            try:
                sample["api_cpu_percent"] = psutil.Process(api_pid).cpu_percent(None) if api_pid else None
                sample["api_rss_bytes"] = psutil.Process(api_pid).memory_info().rss if api_pid else None
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                sample["api_cpu_percent"] = None
                sample["api_rss_bytes"] = None
            postgres_cpu = 0.0
            postgres_rss = 0
            postgres_count = 0
            for process in psutil.process_iter(["name"]):
                try:
                    if (process.info.get("name") or "").lower() in {"postgres.exe", "postgres"}:
                        postgres_cpu += process.cpu_percent(None)
                        postgres_rss += process.memory_info().rss
                        postgres_count += 1
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
            sample["postgres_process_count"] = postgres_count
            sample["postgres_cpu_percent_sum"] = postgres_cpu
            sample["postgres_rss_bytes_sum"] = postgres_rss
            self.samples.append(sample)

    def stop(self) -> dict:
        if self.thread is None:
            return {"available": False, "reason": "psutil is unavailable"}
        self.stop_event.set()
        self.thread.join(timeout=2)
        fields = (
            "host_cpu_percent", "host_memory_percent", "api_cpu_percent", "api_rss_bytes",
            "postgres_cpu_percent_sum", "postgres_rss_bytes_sum", "postgres_process_count",
        )
        result = {"available": bool(self.samples), "samples": len(self.samples)}
        for field in fields:
            values = [sample[field] for sample in self.samples if sample.get(field) is not None]
            if values:
                result[field + "_avg"] = round(sum(values) / len(values), 2)
                result[field + "_max"] = round(max(values), 2)
        return result


metrics = RunMetrics()


@events.test_start.add_listener
def on_test_start(environment, **kwargs):
    metrics.started_at = time.perf_counter()
    metrics.monitor = ResourceMonitor()
    metrics.monitor.start()


@events.test_stop.add_listener
def on_test_stop(environment, **kwargs):
    duration = max(0.001, time.perf_counter() - metrics.started_at) if metrics.started_at else 0.001
    resources = metrics.monitor.stop() if metrics.monitor else {"available": False}
    total = environment.runner.stats.total
    endpoint_stats = []
    for (name, method), entry in sorted(environment.runner.stats.entries.items()):
        endpoint_stats.append({
            "method": method,
            "endpoint": name,
            "requests": entry.num_requests,
            "failures": entry.num_failures,
            "requests_per_second": round(entry.num_requests / duration, 3),
            "min_ms": entry.min_response_time,
            "median_ms": entry.median_response_time,
            "p95_ms": entry.get_response_time_percentile(0.95),
            "p99_ms": entry.get_response_time_percentile(0.99),
            "max_ms": entry.max_response_time,
        })
    summary = {
        "run_name": os.environ.get("SQMS_PERF_RUN_NAME", "locust-run"),
        "actual_duration_seconds": round(duration, 3),
        "configured_ramp_up_seconds": int(os.environ.get("SQMS_PERF_RAMPUP_SECONDS", "0")),
        "steady_state_seconds_estimate": round(max(0, duration - int(os.environ.get("SQMS_PERF_RAMPUP_SECONDS", "0"))), 3),
        "users": {
            "spawned_by_role": dict(metrics.spawned),
            "peak_concurrent_by_role": dict(metrics.peak_by_role),
            "configured_weights": {
                "customer": int(os.environ.get("SQMS_PERF_WEIGHT_CUSTOMER", "85")),
                "staff": int(os.environ.get("SQMS_PERF_WEIGHT_STAFF", "10")),
                "canteen_admin": int(os.environ.get("SQMS_PERF_WEIGHT_CANTEEN_ADMIN", "4")),
                "super_admin": int(os.environ.get("SQMS_PERF_WEIGHT_SUPER_ADMIN", "1")),
            },
        },
        "requests": {
            "total": total.num_requests,
            "successful": total.num_requests - total.num_failures,
            "unexpected_failures": total.num_failures,
            "expected_business_conflicts": metrics.expected_conflicts,
            "requests_per_second": round(total.num_requests / duration, 3),
            "committed_orders": metrics.committed_orders,
            "committed_orders_per_second": round(metrics.committed_orders / duration, 3),
            "min_ms": total.min_response_time,
            "median_ms": total.median_response_time,
            "p95_ms": total.get_response_time_percentile(0.95),
            "p99_ms": total.get_response_time_percentile(0.99),
            "max_ms": total.max_response_time,
        },
        "resources": resources,
        "endpoint_stats": endpoint_stats,
    }
    result_dir = Path(os.environ.get("SQMS_PERF_RESULTS_DIR", Path(__file__).resolve().parent / "results"))
    result_dir.mkdir(parents=True, exist_ok=True)
    (result_dir / f"{summary['run_name']}-summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
