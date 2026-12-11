"""Timestamped, streaming resource samples for isolated Stage 11.2 runs."""

from __future__ import annotations

import asyncio
import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


class ResourceMonitor:
    def __init__(self, engine: AsyncEngine, redis_url: str, output_dir: Path):
        import psutil
        from redis import Redis
        self.psutil = psutil
        self.redis = Redis.from_url(redis_url, socket_connect_timeout=.5, socket_timeout=.5)
        self.engine, self.output_dir = engine, output_dir
        self.phase = "initialization"
        self.api_pid = 0
        self.loadgen_pid = 0
        self.stop_event = asyncio.Event()
        self.task = None
        self.unsafe_reasons: list[str] = []
        self.deadlocks_start = self.max_connections = None
        self.pg_stat_statements_available = False
        self.statement_stats_before = None
        self.sample_count = 0
        self.last_deadlocks = None
        self._process_handles = {}
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._resource_file = (self.output_dir / "resource-samples.csv").open("w", newline="", encoding="utf-8")
        self._resource_fields = ["timestamp_utc", "monotonic_ns", "phase", "host_cpu_percent",
            "host_memory_percent", "host_available_memory_bytes", "api_pid", "api_process_count",
            "api_cpu_percent_sum", "api_private_bytes_sum", "api_root_rss_bytes", "loadgen_pid", "loadgen_process_count",
            "loadgen_cpu_percent_sum", "loadgen_private_bytes_sum", "loadgen_root_rss_bytes", "postgres_process_count",
            "postgres_cpu_percent_sum", "postgres_private_bytes_sum", "postgres_max_process_rss_bytes", "pg_active", "pg_lock_waiters",
            "pg_long_idle_transactions", "pg_max_active_query_s", "pg_global_connections", "pg_deadlocks",
            "redis_ping_ok", "redis_ping_ms", "redis_used_memory_bytes", "redis_cpu_user_seconds",
            "redis_cpu_system_seconds", "redis_connected_clients", "redis_blocked_clients",
            "pg_sample_error", "redis_error"]
        self._csv = csv.DictWriter(self._resource_file, fieldnames=self._resource_fields)
        self._csv.writeheader()
        self._process_file = (self.output_dir / "process-samples.jsonl").open("w", encoding="utf-8")

    async def initialize(self):
        async with self.engine.connect() as db:
            self.max_connections = int((await db.execute(text("SHOW max_connections"))).scalar())
            self.pg_stat_statements_available = bool((await db.execute(text(
                "SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname='pg_stat_statements')"
            ))).scalar())
            self.deadlocks_start = int((await db.execute(text(
                "SELECT deadlocks FROM pg_stat_database WHERE datname=current_database()"
            ))).scalar() or 0)
        if self.pg_stat_statements_available:
            self.statement_stats_before = await self.query_stats()
            if isinstance(self.statement_stats_before, dict):
                self.pg_stat_statements_available = False
        return {"max_connections": self.max_connections,
                "pg_stat_statements_available": self.pg_stat_statements_available,
                "deadlocks_at_start": self.deadlocks_start,
                "process_sample_file": "process-samples.jsonl"}

    async def query_stats(self):
        try:
            async with self.engine.connect() as db:
                rows = (await db.execute(text("""
                    SELECT queryid::text, calls, total_exec_time, mean_exec_time, rows, left(query, 300) AS query
                      FROM pg_stat_statements
                     WHERE dbid=(SELECT oid FROM pg_database WHERE datname=current_database())
                     ORDER BY total_exec_time DESC LIMIT 30
                """))).mappings().all()
            return [dict(row) for row in rows]
        except Exception as exc:
            return {"unavailable": type(exc).__name__}

    def set_phase(self, phase: str, *, loadgen_pid: int | None = None):
        self.phase = phase
        if loadgen_pid is not None:
            self.loadgen_pid = loadgen_pid

    def set_api_pid(self, pid: int):
        self.api_pid = pid

    def _handle(self, pid: int):
        """Reuse psutil objects so interval CPU percentages have a prior sample."""
        process = self._process_handles.get(pid)
        if process is None:
            process = self.psutil.Process(pid)
            self._process_handles[pid] = process
        return process

    async def start(self):
        self.task = asyncio.create_task(self.run())

    async def run(self):
        while not self.stop_event.is_set():
            await self.sample()
            try:
                await asyncio.wait_for(self.stop_event.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                pass

    def _tree(self, role: str, root_pid: int, now_utc: str, mono: int):
        ps = self.psutil
        if not root_pid:
            return {"count": 0, "cpu": 0.0, "private": None, "root_rss": None}
        try:
            root = self._handle(root_pid)
            members = [root, *(self._handle(child.pid) for child in root.children(recursive=True))]
        except (ps.NoSuchProcess, ps.AccessDenied):
            members = []
        total_cpu, total_private, readable_private, count = 0.0, 0, 0, 0
        for proc in members:
            try:
                cpu = proc.cpu_percent(None)
                private = None
                try:
                    memory = proc.memory_full_info()
                    private = getattr(memory, "uss", getattr(memory, "private", None))
                except (ps.NoSuchProcess, ps.AccessDenied, AttributeError):
                    pass
                name = proc.name()
                try:
                    rss = proc.memory_info().rss
                except (ps.NoSuchProcess, ps.AccessDenied):
                    rss = None
                self._process_file.write(json.dumps({"timestamp_utc": now_utc, "monotonic_ns": mono,
                    "phase": self.phase, "role": role, "pid": proc.pid, "ppid": proc.ppid(),
                    "name": name, "cpu_percent": cpu, "rss_bytes": rss,
                    "private_bytes": private}, separators=(",", ":")) + "\n")
                total_cpu += cpu
                if private is not None:
                    total_private += private
                    readable_private += 1
                count += 1
            except (ps.NoSuchProcess, ps.AccessDenied):
                continue
        try:
            root_rss = root.memory_info().rss
        except (ps.NoSuchProcess, ps.AccessDenied, UnboundLocalError):
            root_rss = None
        return {"count": count, "cpu": round(total_cpu, 3),
                "private": total_private if readable_private == count and count else None,
                "root_rss": root_rss}

    async def sample(self):
        ps = self.psutil
        now_utc, mono = datetime.now(timezone.utc).isoformat(), time.monotonic_ns()
        vm = ps.virtual_memory()
        api = self._tree("api", self.api_pid, now_utc, mono)
        loadgen = self._tree("loadgen", self.loadgen_pid, now_utc, mono)
        pg_cpu, pg_private, pg_count, pg_private_count, pg_max_rss = 0.0, 0, 0, 0, None
        pg_processes = []
        for proc in ps.process_iter(["pid", "ppid", "name"]):
            if (proc.info.get("name") or "").lower() not in {"postgres.exe", "postgres"}:
                continue
            try:
                proc = self._handle(proc.pid)
                cpu = proc.cpu_percent(None)
                rss = proc.memory_info().rss
                try:
                    memory = proc.memory_full_info()
                    private = getattr(memory, "uss", getattr(memory, "private", None))
                except (ps.NoSuchProcess, ps.AccessDenied, AttributeError):
                    private = None
                item = {"timestamp_utc": now_utc, "monotonic_ns": mono, "phase": self.phase,
                        "role": "postgres", "pid": proc.pid, "ppid": proc.ppid(),
                        "name": proc.name(), "cpu_percent": cpu, "rss_bytes": rss, "private_bytes": private}
                pg_processes.append(item)
                pg_cpu += cpu
                pg_count += 1
                pg_max_rss = rss if pg_max_rss is None else max(pg_max_rss, rss)
                if private is not None:
                    pg_private += private
                    pg_private_count += 1
            except (ps.NoSuchProcess, ps.AccessDenied):
                pass
        for item in pg_processes:
            self._process_file.write(json.dumps(item, separators=(",", ":")) + "\n")
        row = {"timestamp_utc": now_utc, "monotonic_ns": mono, "phase": self.phase,
            "host_cpu_percent": ps.cpu_percent(None), "host_memory_percent": vm.percent,
            "host_available_memory_bytes": vm.available, "api_pid": self.api_pid,
            "api_process_count": api["count"], "api_cpu_percent_sum": api["cpu"],
            "api_private_bytes_sum": api["private"], "api_root_rss_bytes": api["root_rss"], "loadgen_pid": self.loadgen_pid,
            "loadgen_process_count": loadgen["count"], "loadgen_cpu_percent_sum": loadgen["cpu"],
            "loadgen_private_bytes_sum": loadgen["private"], "loadgen_root_rss_bytes": loadgen["root_rss"], "postgres_process_count": pg_count,
            "postgres_cpu_percent_sum": round(pg_cpu, 3),
            "postgres_private_bytes_sum": pg_private if pg_private_count == pg_count and pg_count else None,
            "postgres_max_process_rss_bytes": pg_max_rss}
        try:
            async with self.engine.connect() as db:
                activity = (await db.execute(text("""
                    SELECT COUNT(*) FILTER (WHERE state='active') AS active,
                           COUNT(*) FILTER (WHERE wait_event_type='Lock') AS lock_waiters,
                           COUNT(*) FILTER (WHERE state='idle in transaction' AND now()-xact_start > interval '5 seconds') AS long_idle_transactions,
                           MAX(EXTRACT(EPOCH FROM now()-query_start)) FILTER (WHERE state='active') AS max_active_query_s,
                           (SELECT COUNT(*) FROM pg_stat_activity) AS global_connections,
                           (SELECT deadlocks FROM pg_stat_database WHERE datname=current_database()) AS deadlocks
                      FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid()
                """))).mappings().one()
                row.update({f"pg_{key}": activity[key] for key in activity})
        except Exception as exc:
            row["pg_sample_error"] = type(exc).__name__
        try:
            before = time.perf_counter()
            pong = await asyncio.to_thread(self.redis.ping)
            info = await asyncio.to_thread(self.redis.info, "memory")
            clients = await asyncio.to_thread(self.redis.info, "clients")
            cpu = await asyncio.to_thread(self.redis.info, "cpu")
            row.update({"redis_ping_ok": bool(pong), "redis_ping_ms": round((time.perf_counter()-before)*1000, 3),
                "redis_used_memory_bytes": info.get("used_memory"),
                "redis_connected_clients": clients.get("connected_clients"),
                "redis_blocked_clients": clients.get("blocked_clients"),
                "redis_cpu_user_seconds": cpu.get("used_cpu_user"),
                "redis_cpu_system_seconds": cpu.get("used_cpu_sys")})
        except Exception as exc:
            row["redis_ping_ok"] = False
            row["redis_error"] = type(exc).__name__
        self._csv.writerow(row)
        self._resource_file.flush()
        self._process_file.flush()
        self.sample_count += 1
        self.last_deadlocks = row.get("pg_deadlocks", self.last_deadlocks)
        available_gib = vm.available / (1024 ** 3)
        if available_gib < 1.0 or vm.percent >= 94:
            reason = f"host memory guard: available={available_gib:.2f} GiB, used={vm.percent:.1f}%"
            if reason not in self.unsafe_reasons:
                self.unsafe_reasons.append(reason)
        if row.get("pg_global_connections") is not None and self.max_connections:
            if row["pg_global_connections"] >= self.max_connections * .85:
                reason = f"PostgreSQL connection guard: {row['pg_global_connections']}/{self.max_connections}"
                if reason not in self.unsafe_reasons:
                    self.unsafe_reasons.append(reason)

    async def stop(self):
        self.stop_event.set()
        if self.task:
            await self.task
        final_stats = await self.query_stats() if self.pg_stat_statements_available else None
        if self.pg_stat_statements_available:
            (self.output_dir / "pg-stat-statements-before.json").write_text(json.dumps(self.statement_stats_before, indent=2, default=str) + "\n", encoding="utf-8")
            (self.output_dir / "pg-stat-statements-after.json").write_text(json.dumps(final_stats, indent=2, default=str) + "\n", encoding="utf-8")
        self._resource_file.close()
        self._process_file.close()
        return {"sample_count": self.sample_count, "unsafe_reasons": self.unsafe_reasons,
            "samples_file": "resource-samples.csv", "process_samples_file": "process-samples.jsonl",
            "deadlocks_at_start": self.deadlocks_start, "deadlocks_at_end": self.last_deadlocks,
            "deadlock_delta": self.last_deadlocks - self.deadlocks_start if self.last_deadlocks is not None and self.deadlocks_start is not None else None,
            "pg_stat_statements_available": self.pg_stat_statements_available}
