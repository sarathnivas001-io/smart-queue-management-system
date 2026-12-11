"""Customer browse, queue, order and history workload."""

from __future__ import annotations

import random
import hashlib
import uuid

from locust import task
from requests.exceptions import RequestException

from metrics import metrics
from scenarios.common import AuthenticatedUser, FIXTURES, RUN_NAME, owned_session_scope, record_run_order, role_weight


class CustomerUser(AuthenticatedUser):
    role_key = "customer"
    weight = role_weight("customer")

    @task(5)
    def browse_menu(self):
        counter = self.random_counter()
        self.browse_shared(counter)
        self.request_json(
            "GET",
            f"/api/v1/canteens/{FIXTURES['canteen_id']}/items/{counter['items'][0]['id']}",
            name="GET /api/v1/canteens/{canteen_id}/items/{item_id}",
        )

    @task(3)
    def check_session_and_queue(self):
        counter = self.random_counter()
        canteen_id = FIXTURES["canteen_id"]
        self.request_json("GET", f"/api/v1/canteens/{canteen_id}/counters/{counter['id']}/sessions",
                          name="GET /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions",
                          params={"status": "ACTIVE", "page": 1, "size": 10})
        self.request_json("GET", f"/api/v1/canteens/{canteen_id}/counters/{counter['id']}/sessions/active",
                          name="GET /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/active")
        self.request_json("GET", f"/api/v1/canteens/{canteen_id}/counters/{counter['id']}/queue",
                          name="GET /api/v1/canteens/{canteen_id}/counters/{counter_id}/queue")

    @task(1)
    def place_order(self):
        counter = self.random_counter()
        if owned_session_scope(counter) is None:
            raise RuntimeError("Refusing benchmark order creation: fixture does not own this dedicated session.")
        item = random.choice(counter["items"])
        run_tag = hashlib.sha256(RUN_NAME.encode("utf-8")).hexdigest()[:8]
        key = f"perf-{FIXTURES['run_id'][:40]}-{run_tag}-{uuid.uuid4().hex}"
        path = (
            f"/api/v1/canteens/{FIXTURES['canteen_id']}/counters/{counter['id']}"
            f"/sessions/{counter['session_id']}/orders"
        )
        body = {"items": [{"menu_item_id": item["id"], "quantity": 1,
                            "confirmed_unit_price": item["price"]}]}
        try:
            result = self.request_json(
                "POST", path, name="POST /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/orders",
                json_body=body, headers={"Idempotency-Key": key}, expected_status=(200, 201),
            )
        except RequestException:
            # A transport retry reuses its original key and payload so a committed
            # first attempt cannot allocate a duplicate order/token.
            result = self.request_json(
                "POST", path, name="POST /api/v1/canteens/{canteen_id}/counters/{counter_id}/sessions/{session_id}/orders",
                json_body=body, headers={"Idempotency-Key": key}, expected_status=(200, 201),
            )
        if result and result.get("id"):
            record_run_order(result["id"])
            if result.get("_perf_http_status") == 201:
                metrics.order_committed()
            self.order_ids.append(result["id"])
            self.order_ids = self.order_ids[-20:]

    @task(1)
    def read_order_history(self):
        self.request_json("GET", "/api/v1/orders/me", name="GET /api/v1/orders/me",
                          params={"page": 1, "size": 20})
        if self.order_ids:
            order_id = random.choice(self.order_ids)
            self.request_json("GET", f"/api/v1/orders/{order_id}", name="GET /api/v1/orders/{order_id}")
