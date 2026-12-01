import asyncio
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

os.environ["DEBUG"] = "false"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.models.audit import AuditLog
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.super_admin_governance import GlobalUserSummary
from app.services import super_admin_governance as governance


class Result:
    def __init__(self, entity=None, count=None, rows=None):
        self.entity = entity
        self.count = count
        self.rows = rows or []

    def scalar_one_or_none(self):
        return self.entity

    def scalar_one(self):
        return self.count

    def scalars(self):
        return self

    def all(self):
        return self.rows


class FakeDatabase:
    def __init__(self, results):
        self.results = iter(results)
        self.statements = []
        self.added = []
        self.commits = 0

    async def execute(self, statement):
        self.statements.append(str(statement))
        return next(self.results)

    def add(self, entity):
        self.added.append(entity)

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        return None

    async def refresh(self, _entity):
        return None


async def run_checks():
    admin = User(id=1, email="root@example.test", full_name="Root", hashed_password="secret", role=UserRole.SUPER_ADMIN, is_active=True)
    customer = User(id=2, email="user@example.test", full_name="Example User", hashed_password="secret", role=UserRole.CUSTOMER, is_active=True, created_at=datetime.now(timezone.utc))
    list_db = FakeDatabase([Result(count=1), Result(rows=[customer])])
    rows, total = await governance.list_global_users(
        list_db, page=1, size=20, search="example", role=UserRole.CUSTOMER, is_active=True
    )
    assert rows == [customer] and total == 1
    combined_query = " ".join(list_db.statements).lower()
    assert "users.email" in combined_query and "users.role" in combined_query and "users.is_active" in combined_query
    summary = GlobalUserSummary.model_validate(rows[0])
    assert set(GlobalUserSummary.model_fields) == {"id", "email", "full_name", "role", "is_active", "created_at"}
    assert not any("password" in field or "token" in field for field in GlobalUserSummary.model_fields)
    print("[PASS] global user directory returns paginated rows with minimal non-secret fields")

    target = User(id=3, email="admin2@example.test", full_name="Admin Two", hashed_password="secret", role=UserRole.CANTEEN_ADMIN, is_active=True)
    status_db = FakeDatabase([Result(), Result(entity=admin), Result(entity=target)])
    published = []
    original_publish = governance.redis_manager.publish_event

    async def fake_publish(**kwargs):
        published.append(kwargs)
        return "privilege-event"

    governance.redis_manager.publish_event = fake_publish
    try:
        updated = await governance.change_user_status(status_db, admin, target.id, False)
    finally:
        governance.redis_manager.publish_event = original_publish
    audit = next(item for item in status_db.added if isinstance(item, AuditLog))
    assert updated.is_active is False and status_db.commits == 1
    assert audit.action == "user.account_status_changed" and audit.details == {"old_is_active": True, "new_is_active": False}
    assert published[0]["event_type"] == "user.privilege_changed" and published[0]["recipient_user_ids"] == [target.id]
    print("[PASS] account status change commits a non-secret audit and publishes session invalidation")

    final_admin = User(id=4, email="last@example.test", full_name="Last Admin", hashed_password="secret", role=UserRole.SUPER_ADMIN, is_active=True)
    protected_db = FakeDatabase([Result(), Result(entity=admin), Result(entity=final_admin), Result(count=1)])
    try:
        await governance.change_user_status(protected_db, admin, final_admin.id, False)
    except governance.FinalActiveSuperAdminError:
        pass
    else:
        raise AssertionError("deactivating the final active Super Admin must fail")
    assert protected_db.commits == 0
    print("[PASS] final active Super Admin deactivation is rejected before commit")


if __name__ == "__main__":
    asyncio.run(run_checks())
