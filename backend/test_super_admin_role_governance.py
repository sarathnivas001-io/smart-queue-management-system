import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

os.environ["DEBUG"] = "false"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi import HTTPException
from jose import jwt

from app.core.config import settings
from app.core.redis import RedisManager
from app.core.security import create_access_token
from app.models.audit import AuditLog
from app.models.enums import UserRole
from app.models.user import User
from app.routers.super_admin import require_recent_super_admin
from app.schemas.super_admin_governance import GlobalUserCreate, GlobalUserSummary, UserRoleUpdate
from app.services import super_admin_governance as governance


class Result:
    def __init__(self, entity=None, scalar=None):
        self.entity = entity
        self.value = scalar

    def scalar_one_or_none(self):
        return self.entity

    def scalar_one(self):
        return self.value


class FakeDatabase:
    def __init__(self, results):
        self.results = iter(results)
        self.added = []
        self.commits = 0
        self.rollbacks = 0
        self.statements = []

    async def execute(self, statement):
        self.statements.append(str(statement))
        return next(self.results)

    def add(self, item):
        self.added.append(item)

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1

    async def refresh(self, _entity):
        return None

    async def flush(self):
        for item in self.added:
            if isinstance(item, User) and item.id is None:
                item.id = 99


def make_user(user_id, role):
    return User(
        id=user_id,
        email=f"user{user_id}@example.test",
        full_name=f"User {user_id}",
        hashed_password="[private-test-hash]",
        role=role,
        is_active=True,
    )


async def run_checks():
    actor = make_user(1, UserRole.SUPER_ADMIN)
    target = make_user(2, UserRole.CUSTOMER)
    db = FakeDatabase([Result(), Result(entity=actor), Result(entity=target)])
    published = []
    original_publish = governance.redis_manager.publish_event

    async def fake_publish(**kwargs):
        published.append(kwargs)
        return "event-test"

    governance.redis_manager.publish_event = fake_publish
    try:
        updated = await governance.change_user_role(db, actor, target.id, UserRole.SUPER_ADMIN)
    finally:
        governance.redis_manager.publish_event = original_publish
    assert updated.role == UserRole.SUPER_ADMIN and db.commits == 1
    audit = next(item for item in db.added if isinstance(item, AuditLog))
    assert audit.actor_user_id == actor.id
    assert audit.details == {"old_role": "CUSTOMER", "new_role": "SUPER_ADMIN"}
    assert "hashed_password" not in audit.details and "user2@example.test" not in str(audit.details)
    assert published and published[0]["event_type"] == "user.privilege_changed"
    assert "pg_advisory_xact_lock" in db.statements[0]
    print("[PASS] role grant commits an audit event and publishes socket invalidation")

    final_admin = make_user(3, UserRole.SUPER_ADMIN)
    final_db = FakeDatabase([
        Result(), Result(entity=final_admin), Result(entity=final_admin), Result(scalar=1),
    ])
    try:
        await governance.change_user_role(final_db, final_admin, final_admin.id, UserRole.CUSTOMER)
    except governance.FinalActiveSuperAdminError:
        assert final_admin.role == UserRole.SUPER_ADMIN
        assert final_db.commits == 0 and not final_db.added
    else:
        raise AssertionError("the final active Super Admin must not be demoted")
    print("[PASS] final active Super Admin demotion is rejected before commit")

    fresh_token = create_access_token(subject=actor.id)
    assert await require_recent_super_admin(current_user=actor, token=fresh_token) is actor
    now = int(datetime.now(timezone.utc).timestamp())
    stale_token = jwt.encode(
        {"sub": str(actor.id), "iat": now - 301, "exp": now + 600},
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )
    try:
        await require_recent_super_admin(current_user=actor, token=stale_token)
    except HTTPException as exc:
        assert exc.status_code == 403
    else:
        raise AssertionError("stale authentication must be rejected")
    print("[PASS] sensitive role changes require authentication within five minutes")

    try:
        UserRoleUpdate.model_validate({"role": "SUPER_ADMIN", "is_active": False})
    except Exception:
        pass
    else:
        raise AssertionError("role request schema must reject mass-assignment fields")
    summary_fields = set(GlobalUserSummary.model_fields)
    assert not {"hashed_password", "phone_number", "token"}.intersection(summary_fields)
    print("[PASS] role mutation rejects extra fields and response schema excludes sensitive fields")

    create_payload = GlobalUserCreate(
        email="  New.Admin@Example.com ", password="secure-test-password", full_name="  New Admin  ",
        role=UserRole.CANTEEN_ADMIN,
    )
    assert create_payload.email == "new.admin@example.com" and create_payload.full_name == "New Admin"
    create_db = FakeDatabase([Result(), Result(entity=actor), Result(scalar=None)])
    original_hash = governance.get_password_hash
    async def fake_hash(_password):
        return "[hashed-test-password]"
    governance.get_password_hash = fake_hash
    try:
        created = await governance.create_global_user(create_db, actor, create_payload)
    finally:
        governance.get_password_hash = original_hash
    create_audit = next(item for item in create_db.added if isinstance(item, AuditLog))
    assert created.id == 99 and created.role == UserRole.CANTEEN_ADMIN and created.is_active
    assert created.hashed_password == "[hashed-test-password]"
    assert create_db.commits == 1 and create_audit.details == {"role": "CANTEEN_ADMIN"}
    assert "secure-test-password" not in str(create_audit.details)
    print("[PASS] Super Admin account creation hashes the password and atomically audits the selected role")

    duplicate_db = FakeDatabase([Result(), Result(entity=actor), Result(entity=12)])
    try:
        await governance.create_global_user(duplicate_db, actor, create_payload)
    except governance.GlobalUserEmailExistsError:
        assert duplicate_db.commits == 0
    else:
        raise AssertionError("duplicate email should be rejected")
    print("[PASS] Super Admin account creation rejects duplicate email")

    try:
        GlobalUserCreate.model_validate({"email": "new@example.com", "password": "password123", "full_name": "New", "role": "STAFF", "is_active": False})
    except Exception:
        pass
    else:
        raise AssertionError("account creation must reject extra privilege/status fields")
    print("[PASS] account creation schema rejects extra mass-assignment fields")

    class ConnectionManager:
        def __init__(self):
            self.closed = []

        async def disconnect_user(self, user_id, code, reason):
            self.closed.append((user_id, code, reason))

    connection_manager = ConnectionManager()
    redis = RedisManager(conn_manager=connection_manager)
    await redis._handle_incoming_message(json.dumps({
        "event_id": "privilege-test",
        "event_type": "user.privilege_changed",
        "recipient_user_ids": [target.id],
        "payload": {"type": "user.privilege_changed", "data": {"user_id": target.id}},
    }))
    assert connection_manager.closed == [(target.id, 1008, "User privileges changed")]
    print("[PASS] shared privilege-change events close local user sockets")

    bootstrap_source = (ROOT / "backend/scripts/bootstrap_super_admin.py").read_text(encoding="utf-8")
    assert "SQMS_ALLOW_SUPER_ADMIN_BOOTSTRAP" in bootstrap_source
    assert "getpass.getpass" in bootstrap_source and "sys.argv" not in bootstrap_source
    assert "active_super_admin_count" in bootstrap_source and "AuditLog" in bootstrap_source
    print("[PASS] bootstrap requires explicit opt-in, interactive secret input and audited first-admin guard")


if __name__ == "__main__":
    asyncio.run(run_checks())
