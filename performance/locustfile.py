"""Entrypoint for isolated SQMS role-mix Locust runs."""

from scenarios.canteen_admin import CanteenAdminUser
from scenarios.customer import CustomerUser
from scenarios.staff import StaffUser
from scenarios.super_admin import SuperAdminUser

__all__ = ["CustomerUser", "StaffUser", "CanteenAdminUser", "SuperAdminUser"]
