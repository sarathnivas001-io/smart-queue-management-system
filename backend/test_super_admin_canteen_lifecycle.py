import asyncio
import os
import sys
from pathlib import Path

os.environ["DEBUG"] = "false"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.models.canteen import Canteen
from app.schemas.canteen import CanteenUpdate
from app.services.canteen_service import CanteenLifecycleConflictError, update_canteen


class Result:
    def __init__(self, scalar=None, entity=None):
        self.value = scalar
        self.entity = entity

    def scalar_one(self):
        return self.value

    def scalar_one_or_none(self):
        return self.entity


class FakeDatabase:
    def __init__(self):
        self.results = iter([])
        self.commits = 0
        self.statements = []

    async def execute(self, statement):
        self.statements.append(str(statement))
        return next(self.results)

    async def commit(self):
        self.commits += 1

    async def refresh(self, _entity):
        return None


async def checks():
    canteen = Canteen(id=17, name="QA Hall", code="QA17", is_active=True)

    blocked = FakeDatabase()
    blocked.results = iter([Result(entity=canteen), Result(scalar=1), Result(scalar=0)])
    try:
        await update_canteen(blocked, canteen, CanteenUpdate(is_active=False))
    except CanteenLifecycleConflictError as exc:
        assert exc.active_sessions == 1 and exc.outstanding_orders == 0
        assert blocked.commits == 0 and canteen.is_active is True
        assert "FOR UPDATE" in blocked.statements[0].upper()
        assert "service_sessions.status" in blocked.statements[1]
    else:
        raise AssertionError("active sessions must prevent deactivation")
    print("[PASS] active sessions block deactivation without committing")

    blocked_orders = FakeDatabase()
    blocked_orders.results = iter([Result(entity=canteen), Result(scalar=0), Result(scalar=2)])
    try:
        await update_canteen(blocked_orders, canteen, CanteenUpdate(is_active=False))
    except CanteenLifecycleConflictError as exc:
        assert exc.active_sessions == 0 and exc.outstanding_orders == 2
        assert blocked_orders.commits == 0 and canteen.is_active is True
        assert "orders.status" in blocked_orders.statements[2]
    else:
        raise AssertionError("outstanding orders must prevent deactivation")
    print("[PASS] outstanding orders block deactivation without committing")

    safe = FakeDatabase()
    safe.results = iter([Result(entity=canteen), Result(scalar=0), Result(scalar=0)])
    updated = await update_canteen(safe, canteen, CanteenUpdate(is_active=False))
    assert updated.is_active is False and safe.commits == 1
    print("[PASS] inactive canteen with no live work can be deactivated")


if __name__ == "__main__":
    asyncio.run(checks())
