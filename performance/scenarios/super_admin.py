"""Read-oriented global Super Admin workload."""

from locust import task

from scenarios.common import AuthenticatedUser, FIXTURES, role_weight


class SuperAdminUser(AuthenticatedUser):
    role_key = "super_admin"
    weight = role_weight("super_admin")

    @task(5)
    def platform_overview_reads(self):
        self.request_json("GET", "/api/v1/super-admin/dashboard", name="GET /api/v1/super-admin/dashboard",
                          params={"window": "24h"})
        self.request_json("GET", "/api/v1/canteens", name="GET /api/v1/canteens",
                          params={"page": 1, "size": 50})

    @task(3)
    def global_directory_reads(self):
        self.request_json("GET", "/api/v1/super-admin/users", name="GET /api/v1/super-admin/users",
                          params={"page": 1, "size": 50})
        self.request_json("GET", "/api/v1/super-admin/audit", name="GET /api/v1/super-admin/audit",
                          params={"page": 1, "size": 50})

    @task(2)
    def administrator_assignment_reads(self):
        self.request_json(
            "GET",
            f"/api/v1/super-admin/canteens/{FIXTURES['canteen_id']}/administrators",
            name="GET /api/v1/super-admin/canteens/{canteen_id}/administrators",
            params={"page": 1, "size": 50},
        )
