"""Shared authenticated client behavior for role-specific workloads."""

from __future__ import annotations

import random
import uuid
from datetime import datetime, timezone
from collections import defaultdict
from threading import Lock

from locust import HttpUser, between
from locust.exception import StopUser
from requests.adapters import HTTPAdapter

from config import ROLE_WEIGHTS, RUN_NAME, THINK_TIME_MAX, THINK_TIME_MIN, load_fixtures
from metrics import metrics


FIXTURES = load_fixtures()
_identity_cursor = defaultdict(int)
_identity_lock = Lock()
_source_cursor = 0
_run_order_ids: set[int] = set()
_run_order_ids_lock = Lock()


def record_run_order(order_id: int) -> None:
    with _run_order_ids_lock:
        _run_order_ids.add(order_id)


def is_tracked_run_order(order_id: int) -> bool:
    with _run_order_ids_lock:
        return order_id in _run_order_ids


def forget_run_order(order_id: int) -> None:
    with _run_order_ids_lock:
        _run_order_ids.discard(order_id)


def owned_session_scope(counter: dict) -> dict | None:
    """Return a verified run-owned scope or fail closed for mutations."""
    ownership = FIXTURES.get("ownership")
    if not isinstance(ownership, dict) or ownership.get("mode") != "dedicated_run":
        return None
    run_id = FIXTURES.get("run_id")
    if ownership.get("run_id") != run_id:
        return None
    if ownership.get("canteen_id") != FIXTURES.get("canteen_id"):
        return None
    counter_id = counter.get("counter_id", counter.get("id"))
    if counter_id not in ownership.get("counter_ids", []):
        return None
    session_id = counter.get("session_id")
    if {"counter_id": counter_id, "session_id": session_id} not in ownership.get("counter_session_pairs", []):
        return None
    try:
        started = datetime.fromisoformat(ownership["started_at_utc"].replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError):
        return None
    if started.tzinfo is None:
        return None
    return {"run_id": run_id, "counter_id": counter_id, "session_id": session_id,
            "started_at": started.astimezone(timezone.utc)}


def is_run_owned_order(order: dict, scope: dict) -> bool:
    """Validate API response identity and creation time before staff mutation."""
    if not isinstance(order, dict) or order.get("session_id") != scope["session_id"]:
        return False
    if not isinstance(order.get("id"), int) or not isinstance(order.get("token_number"), int):
        return False
    try:
        created = datetime.fromisoformat(order["created_at"].replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError):
        return False
    if created.tzinfo is None:
        return False
    return created.astimezone(timezone.utc) >= scope["started_at"]


class SourceBoundAdapter(HTTPAdapter):
    """Bind a simulated client to a loopback source IP without changing rate limits."""

    def __init__(self, source_ip: str):
        self.source_ip = source_ip
        super().__init__(pool_connections=10, pool_maxsize=10, max_retries=0)

    def init_poolmanager(self, connections, maxsize, block=False, **pool_kwargs):
        pool_kwargs["source_address"] = (self.source_ip, 0)
        super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)


class AuthenticatedUser(HttpUser):
    abstract = True
    role_key = ""
    weight = 1
    wait_time = between(THINK_TIME_MIN, THINK_TIME_MAX)

    def on_start(self):
        global _source_cursor
        with _identity_lock:
            pool = FIXTURES["users"][self.role_key]
            index = _identity_cursor[self.role_key]
            _identity_cursor[self.role_key] += 1
            source_index = _source_cursor
            _source_cursor += 1
        self.fixture = pool[index % len(pool)]
        source_octet = 2 + source_index
        if source_octet > 254:
            raise RuntimeError("The local performance source-IP pool is limited to 253 concurrent users.")
        source_ip = f"127.0.0.{source_octet}"
        self.client.mount("http://", SourceBoundAdapter(source_ip))
        self.client.mount("https://", SourceBoundAdapter(source_ip))
        self.auth_headers = {}
        self.order_ids = []
        with self.client.post(
            "/api/v1/auth/login",
            data={"username": self.fixture["email"], "password": self.fixture["password"]},
            name="POST /api/v1/auth/login",
            catch_response=True,
        ) as response:
            if response.status_code != 200:
                response.failure(f"login returned HTTP {response.status_code}")
                raise StopUser()
            try:
                token = response.json()["access_token"]
                self.auth_headers = {"Authorization": f"Bearer {token}"}
                response.success()
            except (ValueError, KeyError):
                response.failure("login response did not contain an access token")
                raise StopUser()
        metrics.start_user(self.role_key)

    def on_stop(self):
        if self.auth_headers:
            metrics.stop_user(self.role_key)

    def request_json(self, method: str, path: str, *, name: str, params=None, json_body=None,
                     headers=None, expected_status: int | tuple[int, ...] = 200, expected_conflict: bool = False):
        request_headers = dict(self.auth_headers)
        if headers:
            request_headers.update(headers)
        with self.client.request(
            method,
            path,
            name=name,
            params=params,
            json=json_body,
            headers=request_headers,
            catch_response=True,
        ) as response:
            if response.status_code == 409 and expected_conflict:
                metrics.conflict_expected()
                response.success()
                return None
            accepted_statuses = expected_status if isinstance(expected_status, tuple) else (expected_status,)
            if response.status_code not in accepted_statuses:
                response.failure(f"HTTP {response.status_code}")
                return None
            if response.status_code == 204:
                response.success()
                return {}
            try:
                payload = response.json()
                if isinstance(payload, dict):
                    payload["_perf_http_status"] = response.status_code
                response.success()
                return payload
            except ValueError:
                response.failure("response was not valid JSON")
                return None

    def random_counter(self):
        return random.choice(FIXTURES["counters"])

    def browse_shared(self, counter):
        canteen_id = FIXTURES["canteen_id"]
        self.request_json("GET", "/api/v1/canteens", name="GET /api/v1/canteens",
                          params={"page": 1, "size": 20})
        self.request_json("GET", f"/api/v1/canteens/{canteen_id}/counters",
                          name="GET /api/v1/canteens/{canteen_id}/counters",
                          params={"page": 1, "size": 50})
        self.request_json("GET", f"/api/v1/canteens/{canteen_id}/categories",
                          name="GET /api/v1/canteens/{canteen_id}/categories",
                          params={"page": 1, "size": 20})
        self.request_json("GET", f"/api/v1/canteens/{canteen_id}/items",
                          name="GET /api/v1/canteens/{canteen_id}/items",
                          params={"counter_id": counter["id"], "page": 1, "size": 50})


def role_weight(role: str) -> int:
    return ROLE_WEIGHTS[role]
