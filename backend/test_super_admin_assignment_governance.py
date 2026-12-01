import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jose import jwt

os.environ["DEBUG"] = "false"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.models.audit import AuditLog
from app.models.canteen import Canteen
from app.models.enums import StaffRole, UserRole
from app.models.user import CanteenStaff, User
from app.core.config import settings
from app.core.deps import require_recent_authentication
from app.core.security import create_access_token
from app.schemas.staff import StaffAssignmentCreate, StaffAssignmentUpdate
from app.services import staff_service
from app.routers.super_admin import assign_canteen_administrator
from app.schemas.super_admin_governance import CanteenAdminAssignmentCreate


class Result:
    def __init__(self, entity=None):
        self.entity = entity

    def scalar_one_or_none(self):
        return self.entity


class FakeDatabase:
    def __init__(self, results):
        self.results = iter(results)
        self.added = []
        self.commits = 0

    async def execute(self, _statement):
        return next(self.results)

    def add(self, item):
        self.added.append(item)

    async def flush(self):
        for item in self.added:
            if isinstance(item, CanteenStaff) and item.id is None:
                item.id = 41

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        return None

    async def refresh(self, _entity):
        return None


async def run_checks():
    admin = User(id=1, email="admin@test.invalid", full_name="Global Admin", hashed_password="x", role=UserRole.SUPER_ADMIN, is_active=True)
    target = User(id=2, email="manager@test.invalid", full_name="Canteen Admin", hashed_password="x", role=UserRole.CANTEEN_ADMIN, is_active=True)
    db = FakeDatabase([Result(entity=target), Result(entity=None)])
    assignment = await staff_service.create_staff_assignment(
        db, 10, StaffAssignmentCreate(user_id=target.id, counter_id=None, staff_role=StaffRole.MANAGER), actor=admin
    )
    audit = next(row for row in db.added if isinstance(row, AuditLog))
    assert assignment.staff_role == StaffRole.MANAGER and assignment.is_active is True
    assert audit.action == "assignment.created" and audit.target_id == str(assignment.id)
    assert audit.details["user_id"] == target.id and audit.details["staff_role"] == "MANAGER"
    assert db.commits == 1
    print("[PASS] CANTEEN_ADMIN manager assignment persists with same-transaction audit")

    require_recent_authentication(create_access_token(admin.id), admin.id)
    try:
        require_recent_authentication(create_access_token(admin.id), admin.id + 1)
    except Exception as exc:
        from fastapi import HTTPException
        assert isinstance(exc, HTTPException) and exc.status_code == 401
    else:
        raise AssertionError("recent authentication must match the authenticated database user")
    old = datetime.now(timezone.utc) - timedelta(minutes=6)
    stale_token = jwt.encode(
        {"sub": str(admin.id), "iat": int(old.timestamp()), "exp": int((old + timedelta(hours=1)).timestamp())},
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )
    try:
        require_recent_authentication(stale_token, admin.id)
    except Exception as exc:
        from fastapi import HTTPException
        assert isinstance(exc, HTTPException) and exc.status_code == 403
    else:
        raise AssertionError("stale authentication must be rejected for privileged mutations")
    print("[PASS] privileged assignment mutations require a matching sign-in within five minutes")

    published = []
    original_publish = staff_service.redis_manager.publish_event

    async def fake_publish(**kwargs):
        published.append(kwargs)
        return "assignment-event"

    staff_service.redis_manager.publish_event = fake_publish
    try:
        update_db = FakeDatabase([])
        updated = await staff_service.update_staff_assignment(
            update_db, assignment, StaffAssignmentUpdate(is_active=False), actor=admin
        )
    finally:
        staff_service.redis_manager.publish_event = original_publish
    update_audit = next(row for row in update_db.added if isinstance(row, AuditLog))
    assert updated.is_active is False and update_audit.action == "assignment.updated"
    assert update_audit.details["old"]["is_active"] is True
    assert update_audit.details["new"]["is_active"] is False
    assert published and published[0]["event_type"] == "assignment.revoked"
    assert published[0]["recipient_user_ids"] == [target.id]
    print("[PASS] revocation audit commits with assignment change and publishes existing G10 invalidation")

    staff_user = User(id=3, email="staff@test.invalid", full_name="Staff", hashed_password="x", role=UserRole.STAFF, is_active=True)
    invalid_db = FakeDatabase([Result(entity=Canteen(id=10, name="Hall", code="H10", is_active=True)), Result(entity=staff_user)])
    try:
        await assign_canteen_administrator(
            10, CanteenAdminAssignmentCreate(user_id=staff_user.id), invalid_db, admin
        )
    except Exception as exc:
        from fastapi import HTTPException
        assert isinstance(exc, HTTPException) and exc.status_code == 400
    else:
        raise AssertionError("global assignment route must constrain targets to CANTEEN_ADMIN")
    assert invalid_db.commits == 0
    print("[PASS] dedicated canteen-admin endpoint rejects STAFF target accounts")


if __name__ == "__main__":
    asyncio.run(run_checks())
