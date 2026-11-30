"""SQMS API Routers package."""

from app.routers.auth import router as auth_router
from app.routers.canteens import router as canteens_router
from app.routers.menu import router as menu_router
from app.routers.orders import customer_router as customer_orders_router
from app.routers.orders import router as orders_router
from app.routers.queue import router as queue_router
from app.routers.session import router as session_router
from app.routers.staff import router as staff_router

__all__ = [
    "auth_router",
    "canteens_router",
    "staff_router",
    "menu_router",
    "session_router",
    "queue_router",
    "orders_router",
    "customer_orders_router",
]
