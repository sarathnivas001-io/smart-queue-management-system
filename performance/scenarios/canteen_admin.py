"""Read-oriented canteen administration workload."""

from locust import task

from scenarios.common import AuthenticatedUser, FIXTURES, role_weight


class CanteenAdminUser(AuthenticatedUser):
    role_key = "canteen_admin"
    weight = role_weight("canteen_admin")

    @task(4)
    def canteen_overview_reads(self):
        canteen_id = FIXTURES["canteen_id"]
        self.request_json("GET", "/api/v1/canteens", name="GET /api/v1/canteens",
                          params={"page": 1, "size": 20})
        self.request_json("GET", f"/api/v1/canteens/{canteen_id}",
                          name="GET /api/v1/canteens/{canteen_id}")
        self.request_json("GET", f"/api/v1/canteens/{canteen_id}/counters",
                          name="GET /api/v1/canteens/{canteen_id}/counters",
                          params={"page": 1, "size": 50})

    @task(3)
    def catalog_and_assignment_reads(self):
        canteen_id = FIXTURES["canteen_id"]
        self.request_json("GET", f"/api/v1/canteens/{canteen_id}/staff",
                          name="GET /api/v1/canteens/{canteen_id}/staff",
                          params={"page": 1, "size": 50})
        self.request_json("GET", f"/api/v1/canteens/{canteen_id}/categories",
                          name="GET /api/v1/canteens/{canteen_id}/categories",
                          params={"page": 1, "size": 50})
        self.request_json("GET", f"/api/v1/canteens/{canteen_id}/items",
                          name="GET /api/v1/canteens/{canteen_id}/items",
                          params={"page": 1, "size": 100})

    @task(2)
    def session_queue_reads(self):
        canteen_id = FIXTURES["canteen_id"]
        counter = self.random_counter()
        self.request_json("GET", f"/api/v1/canteens/{canteen_id}/counters/{counter['id']}/sessions",
                          name="GET sessions",
                          params={"status": "ACTIVE", "page": 1, "size": 20})
        self.request_json("GET", f"/api/v1/canteens/{canteen_id}/counters/{counter['id']}/queue",
                          name="GET queue")
