"""Assigned staff queue, order-read and valid fulfillment workload."""

from __future__ import annotations

from locust import task

from scenarios.common import (
    AuthenticatedUser, FIXTURES, forget_run_order, is_run_owned_order,
    is_tracked_run_order, owned_session_scope, role_weight,
)


class StaffUser(AuthenticatedUser):
    role_key = "staff"
    weight = role_weight("staff")

    def _route(self, suffix: str = "") -> str:
        assigned = self.fixture
        return (
            f"/api/v1/canteens/{FIXTURES['canteen_id']}/counters/{assigned['counter_id']}"
            f"/sessions/{assigned['session_id']}{suffix}"
        )

    @task(4)
    def assigned_service_reads(self):
        canteen_id = FIXTURES["canteen_id"]
        self.request_json("GET", f"/api/v1/canteens/{canteen_id}/staff/me",
                          name="GET /api/v1/canteens/{canteen_id}/staff/me")
        self.request_json("GET", f"/api/v1/canteens/{canteen_id}/counters/{self.fixture['counter_id']}/sessions/active",
                          name="GET /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/active")
        self.request_json("GET", f"/api/v1/canteens/{canteen_id}/counters/{self.fixture['counter_id']}/queue",
                          name="GET /api/v1/canteens/{canteen_id}/counters/{counter_id}/queue")

    @task(3)
    def session_order_snapshot(self):
        self.request_json("GET", self._route("/orders"), name="GET session orders",
                          params={"page": 1, "size": 50})

    @task(1)
    def fulfill_next_order(self):
        scope = owned_session_scope(self.fixture)
        if scope is None:
            raise RuntimeError("Refusing staff queue mutation: fixture does not own this dedicated session.")
        canteen_id = FIXTURES["canteen_id"]
        counter_id = self.fixture["counter_id"]
        queue = self.request_json("GET", f"/api/v1/canteens/{canteen_id}/counters/{counter_id}/queue",
                                  name="GET /api/v1/canteens/{canteen_id}/counters/{counter_id}/queue")
        if not queue or queue.get("next_token_number") is None:
            return
        next_token = queue["next_token_number"]
        pending = self.request_json("GET", self._route("/orders"), name="GET owned pending order",
                                    params={"page": 1, "size": 100, "status": "PENDING"})
        items = pending.get("items", []) if pending else []
        order = next((entry for entry in items
                      if entry.get("token_number") == next_token and is_run_owned_order(entry, scope)
                      and is_tracked_run_order(entry.get("id"))), None)
        if order is None:
            raise RuntimeError("Refusing serve-next: queue head is not a verified order from this benchmark run.")
        advanced = self.request_json("POST", self._route("/serve-next"), name="POST serve-next",
                                     json_body={"expected_current_token": queue["current_serving_token"]})
        if advanced is None:
            return
        if not is_run_owned_order(order, scope) or not is_tracked_run_order(order["id"]):
            raise RuntimeError("Refusing order-status mutation: target is outside the permitted benchmark run.")
        base = self._route(f"/orders/{order['id']}/status")
        for status in ("IN_PREPARATION", "READY_FOR_PICKUP", "COMPLETED"):
            if not is_run_owned_order(order, scope) or not is_tracked_run_order(order["id"]):
                raise RuntimeError("Refusing order-status mutation: target is outside the permitted benchmark run.")
            if self.request_json("PATCH", base, name="PATCH order status",
                                 json_body={"status": status}) is None:
                break
        else:
            forget_run_order(order["id"])
