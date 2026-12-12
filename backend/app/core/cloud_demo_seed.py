"""Fail-closed, manifest-owned synthetic demo data initialization.

This module contains no dotenv loading, network setup, or automatic cleanup.
Callers must provide a verified SQLAlchemy session factory and an explicitly
selected manifest path outside the repository.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import time
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Mapping

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.audit import AuditLog
from app.models.canteen import Canteen, Counter
from app.models.enums import SessionStatus, StaffRole, UserRole
from app.models.menu import Category, MenuItem
from app.models.session import ServiceSession
from app.models.user import CanteenStaff, User


class DemoSeedError(RuntimeError):
    """Safe-to-display failure in preflight, seed, or manifest verification."""


@dataclass(frozen=True)
class AccountSpec:
    key: str
    email: str
    full_name: str
    role: UserRole


@dataclass(frozen=True)
class CanteenSpec:
    key: str
    code: str
    name: str
    location: str


@dataclass(frozen=True)
class ItemSpec:
    key: str
    canteen_key: str
    counter_number: int
    category_number: int
    name: str
    description: str
    price: Decimal
    preparation_minutes: int


CANTEENS = (
    CanteenSpec("canteen_01", "DEMO-SQMS-01", "SQMS Demo Canteen North", "Synthetic campus demo"),
    CanteenSpec("canteen_02", "DEMO-SQMS-02", "SQMS Demo Canteen South", "Synthetic campus demo"),
)
CATEGORY_NAMES = ("Hot Drinks", "Cold Drinks", "Meals", "Snacks", "Desserts")
ACCOUNT_SPECS = (
    AccountSpec("admin_01", "demo.canteen-admin.01@sqms.demo", "Demo Canteen Admin 01", UserRole.CANTEEN_ADMIN),
    AccountSpec("admin_02", "demo.canteen-admin.02@sqms.demo", "Demo Canteen Admin 02", UserRole.CANTEEN_ADMIN),
    AccountSpec("staff_01", "demo.operator.01@sqms.demo", "Demo Operator 01", UserRole.STAFF),
    AccountSpec("staff_02", "demo.operator.02@sqms.demo", "Demo Operator 02", UserRole.STAFF),
    AccountSpec("staff_03", "demo.operator.03@sqms.demo", "Demo Operator 03", UserRole.STAFF),
    AccountSpec("staff_04", "demo.operator.04@sqms.demo", "Demo Operator 04", UserRole.STAFF),
    AccountSpec("customer_01", "demo.customer.01@sqms.demo", "Demo Customer 01", UserRole.CUSTOMER),
    AccountSpec("customer_02", "demo.customer.02@sqms.demo", "Demo Customer 02", UserRole.CUSTOMER),
)
PASSWORD_ACCOUNT_KEYS = tuple(account.key for account in ACCOUNT_SPECS)

_MENU_NAMES = (
    ("Filter Coffee", "hot coffee", "32.00", 5, 1, 1),
    ("Masala Tea", "spiced tea", "24.00", 4, 1, 1),
    ("Cocoa", "hot cocoa", "48.00", 5, 1, 1),
    ("Lemon Cooler", "lemon and mint cooler", "55.00", 2, 2, 1),
    ("Mango Lassi", "mango yogurt drink", "65.00", 3, 2, 1),
    ("Veg Rice Bowl", "vegetable rice bowl", "115.00", 12, 3, 2),
    ("Paneer Wrap", "grilled paneer wrap", "105.00", 10, 3, 2),
    ("Samosa Pair", "two vegetable samosas", "38.00", 6, 4, 2),
    ("Banana Bread", "slice of banana bread", "52.00", 4, 5, 2),
    ("Chocolate Brownie", "baked chocolate brownie", "60.00", 5, 5, 2),
)
ITEM_SPECS = tuple(
    ItemSpec(
        key=f"{canteen.key}_item_{index:02d}",
        canteen_key=canteen.key,
        counter_number=counter_number,
        category_number=category_number,
        name=name,
        description=f"Synthetic portfolio demo item: {description}.",
        price=Decimal(price),
        preparation_minutes=minutes,
    )
    for canteen in CANTEENS
    for index, (name, description, price, minutes, category_number, counter_number) in enumerate(_MENU_NAMES, 1)
)

_SEED_LOCK_ID = 741_208_221_202_612
_MANIFEST_VERSION = 1
_MANIFEST_SUFFIX = ".sqms-cloud-demo-manifest.json"


def validate_password_pair(password: str, confirmation: str) -> None:
    if len(password) < 12 or password != confirmation:
        raise DemoSeedError("Password confirmation failed or did not meet the 12-character minimum.")


def resolve_private_manifest_path(path: str | Path, repository_root: Path) -> Path:
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        raise DemoSeedError("Manifest path must be absolute and stored outside the repository.")
    if candidate.is_symlink():
        raise DemoSeedError("Manifest path must not be a symbolic link.")
    resolved = candidate.resolve(strict=False)
    root = repository_root.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError:
        pass
    else:
        raise DemoSeedError("Manifest path must be outside the repository.")
    if not str(resolved).lower().endswith(_MANIFEST_SUFFIX):
        raise DemoSeedError(f"Manifest path must end with {_MANIFEST_SUFFIX}.")
    if resolved.exists() and (not resolved.is_file() or resolved.is_symlink()):
        raise DemoSeedError("Manifest path must refer to a regular non-symlink file.")
    if not resolved.parent.is_dir():
        raise DemoSeedError("Manifest parent directory must already exist.")
    return resolved


def target_manifest_identity(target: Any) -> dict[str, str]:
    fields = ("neon_host", "neon_branch_id", "database", "database_user", "alembic_revision")
    identity = {field: str(getattr(target, field, "")).strip() for field in fields}
    if any(not value for value in identity.values()):
        raise DemoSeedError("Verified cloud target identity is incomplete.")
    return identity


def dataset_fingerprint() -> str:
    serialized = {
        "canteens": [spec.__dict__ for spec in CANTEENS],
        "categories": list(CATEGORY_NAMES),
        "accounts": [{**spec.__dict__, "role": spec.role.value} for spec in ACCOUNT_SPECS],
        "items": [
            {
                **spec.__dict__,
                "price": str(spec.price),
            }
            for spec in ITEM_SPECS
        ],
        "sessions_per_counter": 1,
        "existing_customer_is_operator_supplied": True,
    }
    encoded = json.dumps(serialized, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _safe_manifest_read(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        raise DemoSeedError("Private manifest could not be parsed; preserve it for operator review.") from None
    if not isinstance(payload, dict) or payload.get("format_version") != _MANIFEST_VERSION:
        raise DemoSeedError("Private manifest format is unsupported; preserve it for operator review.")
    required = {"state", "target", "dataset_sha256", "owner_super_admin_id", "preserved_customer_id", "ids"}
    if not required.issubset(payload):
        raise DemoSeedError("Private manifest is incomplete; preserve it for operator review.")
    if payload.get("state") not in {"prepared", "committed"}:
        raise DemoSeedError("Private manifest state is invalid; preserve it for operator review.")
    return payload


def _atomic_write_manifest(path: Path, payload: dict[str, Any]) -> None:
    encoded = json.dumps(payload, sort_keys=True, indent=2).encode("utf-8") + b"\n"
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", prefix=".sqms-demo-", suffix=".tmp", dir=path.parent, delete=False) as handle:
            temporary_name = handle.name
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(temporary_name, 0o600)
        except OSError:
            # Windows ACL inheritance controls confidentiality there; the CLI
            # and documentation require a user-private parent directory.
            pass
        os.replace(temporary_name, path)
    except Exception:
        if temporary_name:
            try:
                Path(temporary_name).unlink(missing_ok=True)
            except OSError:
                pass
        raise DemoSeedError("Private manifest could not be written; database transaction was not committed.") from None


def _manifest_payload(target: Any, owner_id: int, customer_id: int) -> dict[str, Any]:
    return {
        "format_version": _MANIFEST_VERSION,
        "state": "prepared",
        "target": target_manifest_identity(target),
        "dataset_sha256": dataset_fingerprint(),
        "owner_super_admin_id": int(owner_id),
        "preserved_customer_id": int(customer_id),
        "ids": {"users": {}, "canteens": {}, "counters": {}, "categories": {}, "menu_items": {}, "assignments": {}, "sessions": {}, "audit_logs": {}},
        "counts": {
            "new_users": len(ACCOUNT_SPECS),
            "preserved_customers": 1,
            "canteens": len(CANTEENS),
            "counters": len(CANTEENS) * 2,
            "categories": len(CANTEENS) * len(CATEGORY_NAMES),
            "menu_items": len(ITEM_SPECS),
            "staff_assignments": len(ACCOUNT_SPECS) - 2,
            "active_sessions": len(CANTEENS) * 2,
            "orders_created": 0,
        },
    }


def _ensure_target_manifest(payload: dict[str, Any], target: Any, owner_id: int, customer_id: int) -> None:
    if payload["target"] != target_manifest_identity(target):
        raise DemoSeedError("Manifest target does not match the independently verified cloud database.")
    if payload["dataset_sha256"] != dataset_fingerprint():
        raise DemoSeedError("Manifest dataset definition differs from this tool version.")
    if payload["owner_super_admin_id"] != int(owner_id) or payload["preserved_customer_id"] != int(customer_id):
        raise DemoSeedError("Manifest owner or preserved Customer ID does not match the supplied IDs.")


async def _verify_owner_and_customer(session: AsyncSession, owner_id: int, customer_id: int) -> None:
    if owner_id == customer_id:
        raise DemoSeedError("The Super Admin owner and preserved Customer must be different accounts.")
    owner = await session.get(User, owner_id)
    if owner is None or owner.role != UserRole.SUPER_ADMIN or not owner.is_active:
        raise DemoSeedError("The supplied owner ID is not an active Super Admin account.")
    customer = await session.get(User, customer_id)
    if customer is None or customer.role != UserRole.CUSTOMER or not customer.is_active:
        raise DemoSeedError("The supplied integration account is not an active Customer; it was not modified.")


async def _check_no_seed_conflicts(session: AsyncSession) -> None:
    emails = [spec.email for spec in ACCOUNT_SPECS]
    existing_emails = set((await session.execute(select(User.email).where(User.email.in_(emails)))).scalars())
    if existing_emails:
        raise DemoSeedError("A stable synthetic account email already exists without a matching private manifest.")
    codes = [spec.code for spec in CANTEENS]
    existing_codes = set((await session.execute(select(Canteen.code).where(Canteen.code.in_(codes)))).scalars())
    if existing_codes:
        raise DemoSeedError("A stable synthetic canteen code already exists without a matching private manifest.")


async def _get_id_maps(session: AsyncSession, payload: dict[str, Any]) -> dict[str, dict[str, int]]:
    ids = payload.get("ids")
    expected_groups = ("users", "canteens", "counters", "categories", "menu_items", "assignments", "sessions", "audit_logs")
    if not isinstance(ids, dict) or any(not isinstance(ids.get(group), dict) for group in expected_groups):
        raise DemoSeedError("Manifest record ownership map is malformed.")
    if any(not isinstance(value, int) or value <= 0 for group in expected_groups for value in ids[group].values()):
        raise DemoSeedError("Manifest contains an invalid record ID.")
    return ids


async def _verify_manifest_rows(
    session: AsyncSession,
    payload: dict[str, Any],
    target: Any,
    owner_id: int,
    customer_id: int,
) -> int:
    _ensure_target_manifest(payload, target, owner_id, customer_id)
    ids = await _get_id_maps(session, payload)
    counts = 0

    await _verify_owner_and_customer(session, owner_id, customer_id)
    expected_user_keys = {spec.key for spec in ACCOUNT_SPECS}
    if set(ids["users"]) != expected_user_keys:
        raise DemoSeedError("Manifest account ownership map is incomplete.")
    for spec in ACCOUNT_SPECS:
        user = await session.get(User, ids["users"][spec.key])
        if user is None or user.email != spec.email or user.role != spec.role:
            raise DemoSeedError("A manifest-owned demo account is missing or its identity/role changed.")
        counts += 1

    if set(ids["canteens"]) != {spec.key for spec in CANTEENS}:
        raise DemoSeedError("Manifest canteen ownership map is incomplete.")
    canteens: dict[str, Canteen] = {}
    for spec in CANTEENS:
        row = await session.get(Canteen, ids["canteens"][spec.key])
        if row is None or row.code != spec.code:
            raise DemoSeedError("A manifest-owned canteen is missing or its stable code changed.")
        canteens[spec.key] = row
        counts += 1

    expected_counter_keys = {f"{canteen.key}_counter_{number:02d}" for canteen in CANTEENS for number in (1, 2)}
    if set(ids["counters"]) != expected_counter_keys:
        raise DemoSeedError("Manifest counter ownership map is incomplete.")
    counters: dict[str, Counter] = {}
    for canteen in CANTEENS:
        for number in (1, 2):
            key = f"{canteen.key}_counter_{number:02d}"
            row = await session.get(Counter, ids["counters"][key])
            if row is None or row.canteen_id != canteens[canteen.key].id or row.counter_number != number:
                raise DemoSeedError("A manifest-owned counter is missing or its canteen/number changed.")
            counters[key] = row
            counts += 1

    expected_category_keys = {f"{canteen.key}_category_{number:02d}" for canteen in CANTEENS for number in range(1, 6)}
    if set(ids["categories"]) != expected_category_keys:
        raise DemoSeedError("Manifest category ownership map is incomplete.")
    for canteen in CANTEENS:
        for number, category_name in enumerate(CATEGORY_NAMES, 1):
            key = f"{canteen.key}_category_{number:02d}"
            row = await session.get(Category, ids["categories"][key])
            if row is None or row.canteen_id != canteens[canteen.key].id or row.name != category_name:
                raise DemoSeedError("A manifest-owned category is missing or its canteen/name changed.")
            counts += 1

    expected_item_keys = {spec.key for spec in ITEM_SPECS}
    if set(ids["menu_items"]) != expected_item_keys:
        raise DemoSeedError("Manifest menu-item ownership map is incomplete.")
    for spec in ITEM_SPECS:
        row = await session.get(MenuItem, ids["menu_items"][spec.key])
        counter_key = f"{spec.canteen_key}_counter_{spec.counter_number:02d}"
        category_key = f"{spec.canteen_key}_category_{spec.category_number:02d}"
        if (
            row is None
            or row.canteen_id != canteens[spec.canteen_key].id
            or row.counter_id != counters[counter_key].id
            or row.category_id != ids["categories"][category_key]
            or row.name != spec.name
        ):
            raise DemoSeedError("A manifest-owned menu item is missing or its stable relationship/name changed.")
        counts += 1

    expected_assignment_keys = {"admin_01", "admin_02", "staff_01", "staff_02", "staff_03", "staff_04"}
    if set(ids["assignments"]) != expected_assignment_keys:
        raise DemoSeedError("Manifest assignment ownership map is incomplete.")
    for key in ("admin_01", "admin_02"):
        assignment = await session.get(CanteenStaff, ids["assignments"][key])
        canteen_key = "canteen_01" if key.endswith("01") else "canteen_02"
        if (
            assignment is None
            or assignment.user_id != ids["users"][key]
            or assignment.canteen_id != canteens[canteen_key].id
            or assignment.counter_id is not None
            or assignment.staff_role != StaffRole.MANAGER
        ):
            raise DemoSeedError("A manifest-owned Canteen Admin assignment is missing or its scope/role changed.")
        counts += 1
    for index in range(1, 5):
        key = f"staff_{index:02d}"
        canteen_key = "canteen_01" if index <= 2 else "canteen_02"
        counter_number = 1 if index % 2 else 2
        assignment = await session.get(CanteenStaff, ids["assignments"][key])
        expected_counter = counters[f"{canteen_key}_counter_{counter_number:02d}"].id
        if (
            assignment is None
            or assignment.user_id != ids["users"][key]
            or assignment.canteen_id != canteens[canteen_key].id
            or assignment.counter_id != expected_counter
            or assignment.staff_role != StaffRole.OPERATOR
        ):
            raise DemoSeedError("A manifest-owned operator assignment is missing or its scope/role changed.")
        counts += 1

    expected_session_keys = expected_counter_keys
    if set(ids["sessions"]) != expected_session_keys:
        raise DemoSeedError("Manifest service-session ownership map is incomplete.")
    for canteen in CANTEENS:
        for number in (1, 2):
            key = f"{canteen.key}_counter_{number:02d}"
            row = await session.get(ServiceSession, ids["sessions"][key])
            if row is None or row.counter_id != counters[key].id or row.session_name != "Portfolio Demo Service":
                raise DemoSeedError("A manifest-owned service session is missing or no longer belongs to its counter.")
            # status and token counters deliberately remain mutable; a rerun never resets them.
            counts += 1

    expected_audit_count = len(ACCOUNT_SPECS) + len(expected_assignment_keys)
    if len(ids["audit_logs"]) != expected_audit_count:
        raise DemoSeedError("Manifest audit ownership map is incomplete.")
    for audit_id in ids["audit_logs"].values():
        if await session.get(AuditLog, audit_id) is None:
            raise DemoSeedError("A manifest-owned audit record is missing.")
        counts += 1
    return counts


async def _manifest_record_count(session: AsyncSession, payload: dict[str, Any]) -> tuple[int, int]:
    ids = await _get_id_maps(session, payload)
    total = sum(len(group) for group in ids.values())
    found = 0
    models = {
        "users": User,
        "canteens": Canteen,
        "counters": Counter,
        "categories": Category,
        "menu_items": MenuItem,
        "assignments": CanteenStaff,
        "sessions": ServiceSession,
        "audit_logs": AuditLog,
    }
    for group, model in models.items():
        values = list(ids[group].values())
        if values:
            found += len((await session.execute(select(model.id).where(model.id.in_(values)))).scalars().all())
    return found, total


async def inspect_demo_initialization(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    manifest_path: Path,
    target: Any,
    owner_super_admin_id: int,
    preserved_customer_id: int,
) -> dict[str, Any]:
    """Read-only dataset preflight used by --dry-run and before execution."""
    payload = _safe_manifest_read(manifest_path)
    async with session_factory() as session:
        async with session.begin():
            await session.execute(text("SET TRANSACTION READ ONLY"))
            await _verify_owner_and_customer(session, owner_super_admin_id, preserved_customer_id)
            if payload is not None:
                _ensure_target_manifest(payload, target, owner_super_admin_id, preserved_customer_id)
                if payload["state"] == "committed":
                    await _verify_manifest_rows(
                        session, payload, target, owner_super_admin_id, preserved_customer_id
                    )
                    return {"already_initialized": True, "counts": payload.get("counts", {})}
                found, total = await _manifest_record_count(session, payload)
                if found not in {0, total}:
                    raise DemoSeedError("Prepared manifest has partial database rows; stop for operator reconciliation.")
                if found == total:
                    await _verify_manifest_rows(
                        session, payload, target, owner_super_admin_id, preserved_customer_id
                    )
                    return {"reconcile_committed_manifest": True, "counts": payload.get("counts", {})}
                raise DemoSeedError("A prepared manifest has no committed rows; preserve it and reconcile before retrying.")
            await _check_no_seed_conflicts(session)
    return {
        "already_initialized": False,
        "counts": _manifest_payload(target, owner_super_admin_id, preserved_customer_id)["counts"],
    }


def _audit_for_user(actor_id: int, user: User) -> AuditLog:
    return AuditLog(
        actor_user_id=actor_id,
        actor_label=f"user:{actor_id}",
        action="user.account_created",
        target_type="user",
        target_id=str(user.id),
        outcome="success",
        details={"role": user.role.value, "source": "synthetic_cloud_demo_seed"},
    )


def _audit_for_assignment(actor_id: int, assignment: CanteenStaff) -> AuditLog:
    return AuditLog(
        actor_user_id=actor_id,
        actor_label=f"user:{actor_id}",
        action="assignment.created",
        target_type="canteen_staff_assignment",
        target_id=str(assignment.id),
        outcome="success",
        details={
            "canteen_id": assignment.canteen_id,
            "user_id": assignment.user_id,
            "counter_id": assignment.counter_id,
            "staff_role": assignment.staff_role.value,
            "is_active": assignment.is_active,
        },
    )


async def _create_demo_rows(
    session: AsyncSession,
    *,
    owner_id: int,
    preserved_customer_id: int,
    password_hashes: Mapping[str, str],
    payload: dict[str, Any],
    failure_hook: Callable[[str], None] | None,
) -> None:
    ids = payload["ids"]
    canteens: dict[str, Canteen] = {}
    for spec in CANTEENS:
        row = Canteen(
            name=spec.name,
            code=spec.code,
            location=spec.location,
            is_active=True,
            opening_time=time(8, 0),
            closing_time=time(20, 0),
        )
        session.add(row)
        canteens[spec.key] = row
    await session.flush()
    for spec in CANTEENS:
        ids["canteens"][spec.key] = canteens[spec.key].id

    counters: dict[str, Counter] = {}
    for spec in CANTEENS:
        for number in (1, 2):
            key = f"{spec.key}_counter_{number:02d}"
            row = Counter(canteen_id=canteens[spec.key].id, name=f"Demo Counter {number}", counter_number=number, is_active=True)
            session.add(row)
            counters[key] = row
    await session.flush()
    for key, row in counters.items():
        ids["counters"][key] = row.id

    categories: dict[str, Category] = {}
    for spec in CANTEENS:
        for number, category_name in enumerate(CATEGORY_NAMES, 1):
            key = f"{spec.key}_category_{number:02d}"
            row = Category(canteen_id=canteens[spec.key].id, name=category_name, display_order=number, is_active=True)
            session.add(row)
            categories[key] = row
    await session.flush()
    for key, row in categories.items():
        ids["categories"][key] = row.id

    accounts: dict[str, User] = {}
    for spec in ACCOUNT_SPECS:
        password_hash = password_hashes.get(spec.key)
        if not password_hash:
            raise DemoSeedError("A required password hash is missing; no demo rows were committed.")
        row = User(email=spec.email, full_name=spec.full_name, hashed_password=password_hash, role=spec.role, is_active=True)
        session.add(row)
        accounts[spec.key] = row
    await session.flush()
    for key, row in accounts.items():
        ids["users"][key] = row.id
        audit = _audit_for_user(owner_id, row)
        session.add(audit)
        await session.flush()
        ids["audit_logs"][f"account_{key}"] = audit.id

    for spec in ITEM_SPECS:
        key = f"{spec.canteen_key}_counter_{spec.counter_number:02d}"
        category_key = f"{spec.canteen_key}_category_{spec.category_number:02d}"
        row = MenuItem(
            canteen_id=canteens[spec.canteen_key].id,
            category_id=categories[category_key].id,
            counter_id=counters[key].id,
            name=spec.name,
            description=spec.description,
            price=spec.price,
            is_available=True,
            preparation_time_minutes=spec.preparation_minutes,
        )
        session.add(row)
    await session.flush()
    item_rows = list((await session.execute(select(MenuItem).where(MenuItem.canteen_id.in_([c.id for c in canteens.values()])))).scalars())
    item_by_identity = {(row.canteen_id, row.name): row for row in item_rows}
    for spec in ITEM_SPECS:
        ids["menu_items"][spec.key] = item_by_identity[(canteens[spec.canteen_key].id, spec.name)].id

    if failure_hook:
        failure_hook("after_menu_items")

    assignments: dict[str, CanteenStaff] = {}
    for index in (1, 2):
        canteen_key = f"canteen_{index:02d}"
        key = f"admin_{index:02d}"
        assignments[key] = CanteenStaff(
            user_id=accounts[key].id,
            canteen_id=canteens[canteen_key].id,
            counter_id=None,
            staff_role=StaffRole.MANAGER,
            is_active=True,
        )
    for index in range(1, 5):
        canteen_key = "canteen_01" if index <= 2 else "canteen_02"
        counter_number = 1 if index % 2 else 2
        key = f"staff_{index:02d}"
        assignments[key] = CanteenStaff(
            user_id=accounts[key].id,
            canteen_id=canteens[canteen_key].id,
            counter_id=counters[f"{canteen_key}_counter_{counter_number:02d}"].id,
            staff_role=StaffRole.OPERATOR,
            is_active=True,
        )
    for assignment in assignments.values():
        session.add(assignment)
    await session.flush()
    for key, row in assignments.items():
        ids["assignments"][key] = row.id
        audit = _audit_for_assignment(owner_id, row)
        session.add(audit)
        await session.flush()
        ids["audit_logs"][f"assignment_{key}"] = audit.id

    for canteen in CANTEENS:
        for number in (1, 2):
            key = f"{canteen.key}_counter_{number:02d}"
            row = ServiceSession(
                counter_id=counters[key].id,
                session_name="Portfolio Demo Service",
                status=SessionStatus.ACTIVE,
                last_token_number=0,
                current_serving_token=0,
            )
            session.add(row)
            ids["sessions"][key] = row
    await session.flush()
    for key, row in ids["sessions"].items():
        ids["sessions"][key] = row.id

    # Keep the integration-test Customer explicitly represented but untouched.
    payload["preserved_customer_id"] = int(preserved_customer_id)
    if failure_hook:
        failure_hook("after_all_rows")


async def initialize_demo_dataset(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    manifest_path: Path,
    target: Any,
    owner_super_admin_id: int,
    preserved_customer_id: int,
    password_hashes: Mapping[str, str],
    failure_hook: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Create the synthetic dataset in one transaction, or verify a safe rerun."""
    payload = _safe_manifest_read(manifest_path)
    async with session_factory() as session:
        transaction = await session.begin()
        prepared_written = False
        commit_started = False
        try:
            await session.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": _SEED_LOCK_ID})
            # Re-read after taking the database lock to serialize concurrent attempts.
            payload = _safe_manifest_read(manifest_path)
            await _verify_owner_and_customer(session, owner_super_admin_id, preserved_customer_id)
            if payload is not None:
                _ensure_target_manifest(payload, target, owner_super_admin_id, preserved_customer_id)
                if payload["state"] == "committed":
                    await _verify_manifest_rows(session, payload, target, owner_super_admin_id, preserved_customer_id)
                    await transaction.rollback()
                    return {"already_initialized": True, "counts": payload.get("counts", {})}
                found, total = await _manifest_record_count(session, payload)
                if found == total:
                    await _verify_manifest_rows(session, payload, target, owner_super_admin_id, preserved_customer_id)
                    await transaction.rollback()
                    payload["state"] = "committed"
                    _atomic_write_manifest(manifest_path, payload)
                    return {"reconciled": True, "counts": payload.get("counts", {})}
                if found != 0:
                    raise DemoSeedError("Prepared manifest has partial database rows; stop for operator reconciliation.")
                raise DemoSeedError("Prepared manifest has no committed rows; preserve it and reconcile before retrying.")

            await _check_no_seed_conflicts(session)
            if set(password_hashes) != set(PASSWORD_ACCOUNT_KEYS):
                raise DemoSeedError("Password input must contain exactly the new synthetic accounts; the existing Customer is excluded.")
            missing_hashes = set(PASSWORD_ACCOUNT_KEYS) - set(password_hashes)
            if missing_hashes:
                raise DemoSeedError("Password hashes are incomplete; no demo rows were committed.")
            payload = _manifest_payload(target, owner_super_admin_id, preserved_customer_id)
            await _create_demo_rows(
                session,
                owner_id=owner_super_admin_id,
                preserved_customer_id=preserved_customer_id,
                password_hashes=password_hashes,
                payload=payload,
                failure_hook=failure_hook,
            )
            await _verify_manifest_rows(session, payload, target, owner_super_admin_id, preserved_customer_id)
            _atomic_write_manifest(manifest_path, payload)
            prepared_written = True
            if failure_hook:
                failure_hook("before_commit")
            commit_started = True
            await transaction.commit()
            payload["state"] = "committed"
            _atomic_write_manifest(manifest_path, payload)
            return {"already_initialized": False, "counts": payload["counts"]}
        except DemoSeedError:
            if transaction.is_active:
                await transaction.rollback()
            if prepared_written and not commit_started:
                manifest_path.unlink(missing_ok=True)
            raise
        except Exception as exc:
            if transaction.is_active:
                await transaction.rollback()
            if prepared_written and not commit_started:
                manifest_path.unlink(missing_ok=True)
                raise DemoSeedError("Demo initialization failed and the transaction was rolled back.") from None
            if commit_started:
                raise DemoSeedError(
                    "Commit outcome is uncertain. Preserve the prepared manifest and reconcile before retrying."
                ) from None
            raise DemoSeedError("Demo initialization failed; no credentials or database details were disclosed.") from None


def expected_new_account_password_labels() -> list[tuple[str, str]]:
    return [(spec.key, spec.email) for spec in ACCOUNT_SPECS]


def sanitized_summary(result: Mapping[str, Any]) -> str:
    if result.get("already_initialized"):
        return "Demo dataset already exists; manifest ownership verified and records left unchanged."
    if result.get("reconciled"):
        return "Previously prepared manifest reconciled with committed rows; records left unchanged."
    counts = result.get("counts", {})
    return (
        "Synthetic demo dataset committed: "
        f"{counts.get('canteens', 0)} canteens, {counts.get('counters', 0)} counters, "
        f"{counts.get('new_users', 0)} new accounts, {counts.get('menu_items', 0)} menu items, "
        f"{counts.get('active_sessions', 0)} active sessions, and no seeded orders."
    )
