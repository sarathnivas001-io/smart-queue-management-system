"""Focused target-guard and disposable-PostgreSQL tests for cloud demo tooling.

Run only with an explicitly selected loopback database named sqms_test_*:
    python backend/test_cloud_demo_initialization.py
The suite never loads dotenv files or contacts hosted services.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import func, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

BACKEND_DIR = Path(__file__).resolve().parent
REPOSITORY_ROOT = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.core.cloud_demo_seed import (  # noqa: E402
    ACCOUNT_SPECS,
    CANTEENS,
    ITEM_SPECS,
    PASSWORD_ACCOUNT_KEYS,
    DemoSeedError,
    initialize_demo_dataset,
    inspect_demo_initialization,
    resolve_private_manifest_path,
    sanitized_summary,
    validate_password_pair,
)
from app.core.cloud_initialization import (  # noqa: E402
    CloudInitializationError,
    ExpectedCloudTarget,
    require_cloud_initialization_opt_in,
    require_customer_promotion_allowed,
    repository_alembic_heads,
    validate_static_cloud_target,
    verify_cloud_database_target,
)
from app.core.database_config import build_async_database_config  # noqa: E402
from app.models.audit import AuditLog  # noqa: E402
from app.models.canteen import Canteen, Counter  # noqa: E402
from app.models.enums import OrderStatus, SessionStatus, StaffRole, UserRole  # noqa: E402
from app.models.menu import Category, MenuItem  # noqa: E402
from app.models.order import Order  # noqa: E402
from app.models.session import ServiceSession  # noqa: E402
from app.models.user import CanteenStaff, User  # noqa: E402


EXPECTED = ExpectedCloudTarget(
    neon_host="ep-sqmsdemo-test.region.aws.neon.tech",
    neon_branch_id="br-sqmsdemo-branch01",
    database="sqms_demo",
    database_user="sqms_owner",
    alembic_revision="4e2d91b6a701",
)
GOOD_NEON_URL = "postgresql+asyncpg://sqms_owner@ep-sqmsdemo-test.region.aws.neon.tech/sqms_demo?sslmode=verify-full"


class TargetAndInputGuardTests(unittest.TestCase):
    def test_valid_neon_target_requires_strict_tls(self) -> None:
        validate_static_cloud_target(GOOD_NEON_URL, EXPECTED, [EXPECTED.alembic_revision])
        config = build_async_database_config(GOOD_NEON_URL)
        import ssl

        self.assertEqual(config.connect_args["ssl"].verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(config.connect_args["ssl"].check_hostname)

    def test_localhost_is_rejected(self) -> None:
        with self.assertRaises(CloudInitializationError):
            validate_static_cloud_target(
                "postgresql+asyncpg://sqms_owner@localhost/sqms_demo", EXPECTED, [EXPECTED.alembic_revision]
            )

    def test_local_database_is_rejected(self) -> None:
        with self.assertRaises(CloudInitializationError):
            validate_static_cloud_target(
                "postgresql+asyncpg://sqms_owner@ep-sqmsdemo-test.region.aws.neon.tech/sqms_local",
                EXPECTED,
                [EXPECTED.alembic_revision],
            )

    def test_unexpected_endpoint_is_rejected(self) -> None:
        with self.assertRaises(CloudInitializationError):
            validate_static_cloud_target(
                GOOD_NEON_URL.replace(EXPECTED.neon_host, "ep-other.region.aws.neon.tech"),
                EXPECTED,
                [EXPECTED.alembic_revision],
            )

    def test_unexpected_database_is_rejected(self) -> None:
        with self.assertRaises(CloudInitializationError):
            validate_static_cloud_target(GOOD_NEON_URL.replace("/sqms_demo", "/postgres"), EXPECTED, [EXPECTED.alembic_revision])

    def test_unexpected_database_user_is_rejected(self) -> None:
        with self.assertRaises(CloudInitializationError):
            validate_static_cloud_target(GOOD_NEON_URL.replace("sqms_owner", "other_role"), EXPECTED, [EXPECTED.alembic_revision])

    def test_pooler_endpoint_is_rejected(self) -> None:
        pooler = GOOD_NEON_URL.replace("ep-sqmsdemo-test", "ep-sqmsdemo-test-pooler")
        with self.assertRaises(CloudInitializationError):
            validate_static_cloud_target(pooler, EXPECTED, [EXPECTED.alembic_revision])

    def test_non_strict_neon_tls_option_is_rejected(self) -> None:
        unsafe = GOOD_NEON_URL.replace("sslmode=verify-full", "sslmode=disable")
        with self.assertRaises(CloudInitializationError):
            validate_static_cloud_target(unsafe, EXPECTED, [EXPECTED.alembic_revision])

    def test_repository_revision_must_match(self) -> None:
        with self.assertRaises(CloudInitializationError):
            validate_static_cloud_target(GOOD_NEON_URL, EXPECTED, ["old-revision"])

    def test_expected_revision_matches_single_repository_head(self) -> None:
        self.assertEqual(repository_alembic_heads(REPOSITORY_ROOT), ["4e2d91b6a701"])

    def test_malformed_expected_branch_id_is_rejected(self) -> None:
        malformed = ExpectedCloudTarget(
            neon_host=EXPECTED.neon_host,
            neon_branch_id="main",
            database=EXPECTED.database,
            database_user=EXPECTED.database_user,
            alembic_revision=EXPECTED.alembic_revision,
        )
        with self.assertRaises(CloudInitializationError):
            validate_static_cloud_target(GOOD_NEON_URL, malformed, [EXPECTED.alembic_revision])

    def test_missing_cloud_opt_in_is_rejected(self) -> None:
        with self.assertRaises(CloudInitializationError):
            require_cloud_initialization_opt_in({})

    def test_customer_cannot_be_promoted_by_cloud_bootstrap(self) -> None:
        with self.assertRaises(CloudInitializationError):
            require_customer_promotion_allowed(cloud_mode=True, existing_role="CUSTOMER")
        require_customer_promotion_allowed(cloud_mode=False, existing_role="CUSTOMER")
        require_customer_promotion_allowed(cloud_mode=True, existing_role="STAFF")

    def test_branch_id_confirmation_is_checked_before_connect(self) -> None:
        async def scenario() -> None:
            with self.assertRaises(CloudInitializationError):
                await verify_cloud_database_target(
                    None,
                    GOOD_NEON_URL,
                    EXPECTED,
                    [EXPECTED.alembic_revision],
                    confirmed_branch_id="br-wrong-branch01",
                    connect_args={},
                )

        asyncio.run(scenario())

    def test_password_pair_requires_match_and_minimum(self) -> None:
        validate_password_pair("long-test-password", "long-test-password")
        with self.assertRaises(DemoSeedError):
            validate_password_pair("short", "short")
        with self.assertRaises(DemoSeedError):
            validate_password_pair("long-test-password", "different-password")

    def test_manifest_path_must_be_outside_repository(self) -> None:
        manifest = REPOSITORY_ROOT / "private.sqms-cloud-demo-manifest.json"
        with self.assertRaises(DemoSeedError):
            resolve_private_manifest_path(manifest, REPOSITORY_ROOT)

    def test_manifest_path_requires_expected_suffix(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(DemoSeedError):
                resolve_private_manifest_path(Path(temporary) / "manifest.json", REPOSITORY_ROOT)

    def test_private_external_manifest_path_is_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            resolved = resolve_private_manifest_path(
                Path(temporary) / "demo.sqms-cloud-demo-manifest.json", REPOSITORY_ROOT
            )
            self.assertTrue(resolved.is_absolute())

    def test_seed_shape_is_fixed_and_has_no_password_account_for_existing_customer(self) -> None:
        self.assertEqual(len(CANTEENS), 2)
        self.assertEqual(len(ACCOUNT_SPECS), len(PASSWORD_ACCOUNT_KEYS))
        self.assertEqual(len(ITEM_SPECS), 20)
        self.assertEqual(sum(account.role == UserRole.CUSTOMER for account in ACCOUNT_SPECS), 2)


class DisposableDatabaseLifecycleTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        raw_url = os.environ.get("SQMS_CLOUD_SEED_TEST_DATABASE_URL", "") or os.environ.get("DATABASE_URL", "")
        if not raw_url:
            raise RuntimeError("Set SQMS_CLOUD_SEED_TEST_DATABASE_URL to a disposable local sqms_test_* database.")
        url = make_url(raw_url)
        host = (url.host or "").lower()
        try:
            import ipaddress

            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = host == "localhost"
        if not loopback or not (url.database or "").startswith("sqms_test_"):
            raise RuntimeError("Refusing integration tests: target must be loopback and database must start sqms_test_.")
        cls.target_database = url.database
        config = build_async_database_config(url)
        cls.engine = create_async_engine(config.url, connect_args=config.connect_args, pool_size=4, max_overflow=0)
        cls.session_factory = async_sessionmaker(cls.engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)

    async def asyncSetUp(self) -> None:
        # SQLAlchemy async database calls can exceed unittest's 100ms debug
        # callback threshold on Windows; report only genuinely slow test work.
        asyncio.get_running_loop().slow_callback_duration = 1.0

    async def asyncTearDown(self) -> None:
        await self.engine.dispose()

    async def test_database_seed_lifecycle_and_safety(self) -> None:
        async with self.engine.connect() as connection:
            actual_name = (await connection.execute(text("SELECT current_database()"))).scalar_one()
        self.assertEqual(actual_name, self.target_database)

        # This test database was freshly migrated for this run and must be empty.
        async with self.session_factory() as session:
            async with session.begin():
                for model in (User, Canteen, Counter, Category, MenuItem, CanteenStaff, ServiceSession, Order, AuditLog):
                    count = int((await session.execute(select(func.count()).select_from(model))).scalar_one())
                    self.assertEqual(count, 0, f"Expected empty disposable test table {model.__tablename__}.")
                owner = User(email="owner@sqms.test", full_name="Test Owner", hashed_password="owner-hash", role=UserRole.SUPER_ADMIN, is_active=True)
                customer = User(email="integration-customer@sqms.test", full_name="Hosted Integration Customer", hashed_password="customer-hash-original", role=UserRole.CUSTOMER, is_active=True)
                session.add_all([owner, customer])
                await session.flush()
                owner_id, customer_id = owner.id, customer.id

        target = ExpectedCloudTarget(
            neon_host="ep-test-only.region.aws.neon.tech",
            neon_branch_id="br-test-only-branch01",
            database="sqms_demo_test",
            database_user="sqms_test_owner",
            alembic_revision="4e2d91b6a701",
        )
        with tempfile.TemporaryDirectory() as temporary:
            manifest = Path(temporary) / "test.sqms-cloud-demo-manifest.json"
            dry_run = await inspect_demo_initialization(
                self.session_factory,
                manifest_path=manifest,
                target=target,
                owner_super_admin_id=owner_id,
                preserved_customer_id=customer_id,
            )
            self.assertFalse(dry_run["already_initialized"])
            self.assertEqual(dry_run["counts"]["menu_items"], 20)
            self.assertEqual(dry_run["counts"]["preserved_customers"], 1)
            self.assertFalse(manifest.exists())
            async with self.session_factory() as session:
                self.assertEqual(int((await session.execute(select(func.count()).select_from(Canteen))).scalar_one()), 0)

            hashes = {key: f"argon2-test-hash-{key}" for key in PASSWORD_ACCOUNT_KEYS}

            def fail_after_partial_rows(stage: str) -> None:
                if stage == "after_menu_items":
                    raise RuntimeError("injected rollback test")

            with self.assertRaises(DemoSeedError):
                await initialize_demo_dataset(
                    self.session_factory,
                    manifest_path=manifest,
                    target=target,
                    owner_super_admin_id=owner_id,
                    preserved_customer_id=customer_id,
                    password_hashes=hashes,
                    failure_hook=fail_after_partial_rows,
                )
            self.assertFalse(manifest.exists())
            async with self.session_factory() as session:
                self.assertEqual(int((await session.execute(select(func.count()).select_from(Canteen))).scalar_one()), 0)
                self.assertEqual(int((await session.execute(select(func.count()).select_from(User))).scalar_one()), 2)

            first, concurrent = await asyncio.gather(
                initialize_demo_dataset(
                    self.session_factory,
                    manifest_path=manifest,
                    target=target,
                    owner_super_admin_id=owner_id,
                    preserved_customer_id=customer_id,
                    password_hashes=hashes,
                ),
                initialize_demo_dataset(
                    self.session_factory,
                    manifest_path=manifest,
                    target=target,
                    owner_super_admin_id=owner_id,
                    preserved_customer_id=customer_id,
                    password_hashes=hashes,
                ),
            )
            self.assertEqual({first.get("already_initialized", False), concurrent.get("already_initialized", False)}, {False, True})

            prepared = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(prepared["state"], "committed")
            prepared["state"] = "prepared"  # Simulate process loss after DB commit but before manifest promotion.
            manifest.write_text(json.dumps(prepared), encoding="utf-8")
            reconciliation = await initialize_demo_dataset(
                self.session_factory,
                manifest_path=manifest,
                target=target,
                owner_super_admin_id=owner_id,
                preserved_customer_id=customer_id,
                password_hashes={},
            )
            self.assertTrue(reconciliation["reconciled"])
            self.assertEqual(json.loads(manifest.read_text(encoding="utf-8"))["state"], "committed")

            async with self.session_factory() as session:
                counts = {}
                for label, model in (
                    ("users", User), ("canteens", Canteen), ("counters", Counter), ("categories", Category),
                    ("menu_items", MenuItem), ("assignments", CanteenStaff), ("sessions", ServiceSession), ("audit", AuditLog), ("orders", Order),
                ):
                    counts[label] = int((await session.execute(select(func.count()).select_from(model))).scalar_one())
                self.assertEqual(counts, {"users": 10, "canteens": 2, "counters": 4, "categories": 10, "menu_items": 20, "assignments": 6, "sessions": 4, "audit": 14, "orders": 0})
                customer_after = await session.get(User, customer_id)
                self.assertEqual(customer_after.role, UserRole.CUSTOMER)
                self.assertTrue(customer_after.is_active)
                self.assertEqual(customer_after.hashed_password, "customer-hash-original")
                manager_count = int((await session.execute(select(func.count()).select_from(CanteenStaff).where(CanteenStaff.staff_role == StaffRole.MANAGER))).scalar_one())
                operator_count = int((await session.execute(select(func.count()).select_from(CanteenStaff).where(CanteenStaff.staff_role == StaffRole.OPERATOR))).scalar_one())
                self.assertEqual((manager_count, operator_count), (2, 4))
                role_counts = {
                    role: int((await session.execute(select(func.count()).select_from(User).where(User.role == role))).scalar_one())
                    for role in (UserRole.SUPER_ADMIN, UserRole.CANTEEN_ADMIN, UserRole.STAFF, UserRole.CUSTOMER)
                }
                self.assertEqual(role_counts, {UserRole.SUPER_ADMIN: 1, UserRole.CANTEEN_ADMIN: 2, UserRole.STAFF: 4, UserRole.CUSTOMER: 3})
                relation_rows = (await session.execute(
                    select(MenuItem.canteen_id, Category.canteen_id, Counter.canteen_id)
                    .join(Category, (MenuItem.canteen_id == Category.canteen_id) & (MenuItem.category_id == Category.id))
                    .join(Counter, (MenuItem.canteen_id == Counter.canteen_id) & (MenuItem.counter_id == Counter.id))
                )).all()
                self.assertEqual(len(relation_rows), 20)
                self.assertTrue(all(menu_canteen == category_canteen == counter_canteen for menu_canteen, category_canteen, counter_canteen in relation_rows))
                sessions = list((await session.execute(select(ServiceSession).order_by(ServiceSession.id))).scalars())
                self.assertTrue(all(row.status == SessionStatus.ACTIVE and row.last_token_number == 0 and row.current_serving_token == 0 for row in sessions))
                session_id = sessions[0].id
                await session.execute(
                    update(ServiceSession).where(ServiceSession.id == session_id).values(last_token_number=1)
                )
                session.add(Order(
                    user_id=customer_id,
                    session_id=session_id,
                    order_number="TEST-HISTORICAL-ORDER-1",
                    token_number=1,
                    status=OrderStatus.PLACED,
                    total_amount="32.00",
                    idempotency_key="test-history-order-key-1",
                ))
                await session.commit()

            # Rerun is a pure ownership verification: it does not overwrite mutable
            # session state or remove any order history.
            rerun = await initialize_demo_dataset(
                self.session_factory,
                manifest_path=manifest,
                target=target,
                owner_super_admin_id=owner_id,
                preserved_customer_id=customer_id,
                password_hashes={},
            )
            self.assertTrue(rerun["already_initialized"])
            async with self.session_factory() as session:
                preserved_session = await session.get(ServiceSession, session_id)
                self.assertEqual(preserved_session.last_token_number, 1)
                self.assertEqual(preserved_session.current_serving_token, 0)
                self.assertEqual(int((await session.execute(select(func.count()).select_from(Order))).scalar_one()), 1)
                self.assertEqual((await session.execute(select(User.email).where(User.id == customer_id))).scalar_one(), "integration-customer@sqms.test")

            manifest_text = manifest.read_text(encoding="utf-8")
            self.assertNotIn("customer-hash-original", manifest_text)
            self.assertNotIn("argon2-test-hash", manifest_text)
            self.assertNotIn("long-test-password", manifest_text)
            summary = sanitized_summary(first if not first.get("already_initialized") else concurrent)
            self.assertNotIn("password", summary.lower())

            # Without the ownership manifest, stable identifiers fail closed.
            missing_manifest = Path(temporary) / "other.sqms-cloud-demo-manifest.json"
            with self.assertRaises(DemoSeedError):
                await inspect_demo_initialization(
                    self.session_factory,
                    manifest_path=missing_manifest,
                    target=target,
                    owner_super_admin_id=owner_id,
                    preserved_customer_id=customer_id,
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
