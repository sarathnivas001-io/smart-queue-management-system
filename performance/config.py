"""Runtime configuration for isolated SQMS performance scenarios."""

from __future__ import annotations

import json
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parent
FIXTURE_FILE = Path(os.environ.get("SQMS_PERF_FIXTURE_FILE", ROOT / ".local" / "perf_fixtures.json"))
RESULTS_DIR = Path(os.environ.get("SQMS_PERF_RESULTS_DIR", ROOT / "results"))
BASE_URL = os.environ.get("SQMS_PERF_BASE_URL", "http://127.0.0.1:18111").rstrip("/")
ROLE_WEIGHTS = {
    "customer": int(os.environ.get("SQMS_PERF_WEIGHT_CUSTOMER", "85")),
    "staff": int(os.environ.get("SQMS_PERF_WEIGHT_STAFF", "10")),
    "canteen_admin": int(os.environ.get("SQMS_PERF_WEIGHT_CANTEEN_ADMIN", "4")),
    "super_admin": int(os.environ.get("SQMS_PERF_WEIGHT_SUPER_ADMIN", "1")),
}
THINK_TIME_MIN = float(os.environ.get("SQMS_PERF_THINK_TIME_MIN", "2.0"))
THINK_TIME_MAX = float(os.environ.get("SQMS_PERF_THINK_TIME_MAX", "4.0"))
RUN_NAME = os.environ.get("SQMS_PERF_RUN_NAME", "locust-run")


def load_fixtures() -> dict:
    if not FIXTURE_FILE.is_file():
        raise RuntimeError(
            f"Performance fixtures are missing at {FIXTURE_FILE}. Run performance/fixtures/seed_data.py first."
        )
    data = json.loads(FIXTURE_FILE.read_text(encoding="utf-8"))
    required = {"database", "run_id", "canteen_id", "counters", "users"}
    missing = required.difference(data)
    if missing:
        raise RuntimeError(f"Performance fixture metadata is missing keys: {sorted(missing)}")
    if not data["database"].startswith("sqms_test_perf_"):
        raise RuntimeError("Performance fixture database name must start with sqms_test_perf_.")
    for role in ROLE_WEIGHTS:
        if not data["users"].get(role):
            raise RuntimeError(f"No performance identities were seeded for role '{role}'.")
        if ROLE_WEIGHTS[role] < 1:
            raise RuntimeError(f"Role weight '{role}' must be at least 1.")
    if THINK_TIME_MIN <= 0 or THINK_TIME_MAX < THINK_TIME_MIN:
        raise RuntimeError("Think time must be positive and maximum must not be below minimum.")
    return data
