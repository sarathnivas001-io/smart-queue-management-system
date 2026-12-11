"""Read-only integrity validation against PostgreSQL performance-test data."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import make_url


ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(ROOT))

from app.database import AsyncSessionLocal, engine


CHECKS = {
    "duplicate_session_tokens": """
        SELECT COUNT(*) FROM (
          SELECT session_id, token_number FROM orders GROUP BY session_id, token_number HAVING COUNT(*) > 1
        ) duplicates
    """,
    "duplicate_idempotency_keys": """
        SELECT COUNT(*) FROM (
          SELECT idempotency_key FROM orders GROUP BY idempotency_key HAVING COUNT(*) > 1
        ) duplicates
    """,
    "orphaned_order_items": """
        SELECT COUNT(*) FROM order_items oi LEFT JOIN orders o ON o.id = oi.order_id WHERE o.id IS NULL
    """,
    "order_total_mismatches": """
        SELECT COUNT(*) FROM orders o
        LEFT JOIN (SELECT order_id, SUM(subtotal) AS amount FROM order_items GROUP BY order_id) lines
          ON lines.order_id = o.id
        WHERE COALESCE(lines.amount, 0) <> o.total_amount
    """,
    "item_subtotal_mismatches": """
        SELECT COUNT(*) FROM order_items WHERE subtotal <> unit_price * quantity OR quantity <= 0
    """,
    "order_session_counter_ownership_mismatches": """
        SELECT COUNT(*) FROM orders o
        JOIN service_sessions s ON s.id = o.session_id
        JOIN counters c ON c.id = s.counter_id
        JOIN order_items oi ON oi.order_id = o.id
        JOIN menu_items mi ON mi.id = oi.menu_item_id
        WHERE mi.canteen_id <> c.canteen_id OR mi.counter_id <> c.id
    """,
    "multiple_active_sessions_per_counter": """
        SELECT COUNT(*) FROM (
          SELECT counter_id FROM service_sessions WHERE status = 'ACTIVE' GROUP BY counter_id HAVING COUNT(*) > 1
        ) duplicates
    """,
    "unfinished_orders_in_closed_sessions": """
        SELECT COUNT(*) FROM orders o JOIN service_sessions s ON s.id = o.session_id
        WHERE s.status = 'CLOSED' AND o.status NOT IN ('COMPLETED', 'CANCELLED')
    """,
}


async def main() -> int:
    raw_url = os.environ.get("DATABASE_URL", "")
    db_name = make_url(raw_url).database if raw_url else None
    expected = os.environ.get("SQMS_PERF_DATABASE", "")
    if not db_name or not db_name.startswith("sqms_test_perf_") or db_name != expected:
        raise SystemExit("Refusing to validate: DATABASE_URL must exactly match SQMS_PERF_DATABASE (sqms_test_perf_*).")

    async with AsyncSessionLocal() as db:
        results = {}
        for name, query in CHECKS.items():
            results[name] = int((await db.execute(text(query))).scalar_one())
        results["order_count"] = int((await db.execute(text("SELECT COUNT(*) FROM orders"))).scalar_one())
        results["order_item_count"] = int((await db.execute(text("SELECT COUNT(*) FROM order_items"))).scalar_one())
        results["idempotency_key_count"] = int((await db.execute(text("SELECT COUNT(DISTINCT idempotency_key) FROM orders"))).scalar_one())
        results["session_count"] = int((await db.execute(text("SELECT COUNT(*) FROM service_sessions"))).scalar_one())
        results["valid"] = all(results[name] == 0 for name in CHECKS)

    output = {
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "database": db_name,
        **results,
    }
    result_dir = ROOT / "performance" / "results"
    result_dir.mkdir(parents=True, exist_ok=True)
    requested_output = Path(os.environ.get("SQMS_PERF_INTEGRITY_FILENAME", f"{db_name}-integrity.json"))
    filename = (result_dir / requested_output).resolve()
    try:
        filename.relative_to(result_dir.resolve())
    except ValueError:
        raise SystemExit("Refusing an integrity output path outside performance/results/.")
    if filename.suffix.lower() != ".json":
        raise SystemExit("Integrity result output must be a JSON file under performance/results/.")
    filename.parent.mkdir(parents=True, exist_ok=True)
    filename.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(output, indent=2))
    await engine.dispose()
    return 0 if results["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
