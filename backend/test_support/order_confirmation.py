"""Safe fixtures for API contract regression tests."""

from copy import deepcopy
from decimal import Decimal

import psycopg
from sqlalchemy.engine import make_url

from app.core.config import settings


def attach_confirmed_prices(payload):
    """Fill prices in legacy integration fixtures, only against an isolated test DB.

    Explicit prices are preserved so stale-price and idempotency scenarios remain
    testable. Application requests do not use this helper.
    """
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        return payload
    order_items = payload["items"]
    missing = {
        int(item["menu_item_id"])
        for item in order_items
        if isinstance(item, dict)
        and "confirmed_unit_price" not in item
        and isinstance(item.get("menu_item_id"), int)
    }
    if not missing:
        return payload

    url = make_url(str(settings.DATABASE_URL))
    if not url.database or not url.database.startswith("sqms_test_"):
        raise RuntimeError("Order fixture price lookup refused: DATABASE_URL must name a sqms_test_* database.")
    with psycopg.connect(
        host=url.host,
        port=url.port or 5432,
        user=url.username,
        password=url.password,
        dbname=url.database,
    ) as conn:
        prices = dict(conn.execute(
            "SELECT id, price FROM public.menu_items WHERE id = ANY(%s)",
            (list(missing),),
        ).fetchall())

    prepared = deepcopy(payload)
    for item in prepared["items"]:
        if "confirmed_unit_price" not in item:
            price = prices.get(int(item["menu_item_id"]))
            if price is not None:
                item["confirmed_unit_price"] = format(Decimal(str(price)).quantize(Decimal("0.01")), "f")
    return prepared
