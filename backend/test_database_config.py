"""Focused URL and TLS compatibility tests for the asyncpg configuration."""

import ssl
import unittest
import warnings

from sqlalchemy.engine import URL
from sqlalchemy.engine import make_url
from alembic.config import Config

from app.core.database_config import build_async_database_config


class DatabaseConfigTests(unittest.TestCase):
    def test_generic_local_postgresql_url_uses_asyncpg(self):
        config = build_async_database_config(
            "postgresql://sqms_user:localpass@127.0.0.1:5432/sqms_local"
        )
        self.assertEqual(config.url.drivername, "postgresql+asyncpg")
        self.assertEqual(config.url.database, "sqms_local")
        self.assertEqual(config.connect_args, {})

    def test_explicit_asyncpg_driver_is_preserved(self):
        config = build_async_database_config(
            "postgresql+asyncpg://sqms_user:localpass@localhost/sqms_local"
        )
        self.assertEqual(config.url.drivername, "postgresql+asyncpg")

    def test_neon_direct_and_pooled_urls_use_strict_tls(self):
        for host in (
            "ep-example.us-east-2.aws.neon.tech",
            "ep-example-pooler.us-east-2.aws.neon.tech",
        ):
            with self.subTest(host=host):
                config = build_async_database_config(
                    URL.create(
                        "postgresql",
                        username="sqms_user",
                        password="secret",
                        host=host,
                        database="neondb",
                        query={"sslmode": "require", "channel_binding": "require"},
                    )
                )
                context = config.connect_args["ssl"]
                self.assertIsInstance(context, ssl.SSLContext)
                self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
                self.assertTrue(context.check_hostname)
                self.assertNotIn("sslmode", config.url.query)
                self.assertNotIn("channel_binding", config.url.query)

    def test_encoded_password_is_preserved_and_redacted_when_rendered(self):
        password = "p@ss:/?#%word"
        original = URL.create(
            "postgresql+asyncpg",
            username="sqms_user",
            password=password,
            host="localhost",
            database="sqms_local",
        )
        config = build_async_database_config(original)
        self.assertEqual(config.url.password, password)
        self.assertNotIn(password, config.url.render_as_string(hide_password=True))

    def test_percent_encoded_password_round_trips_through_alembic_config(self):
        password = "p@ss:/?#%word"
        original = URL.create(
            "postgresql",
            username="sqms_user",
            password=password,
            host="localhost",
            database="sqms_local",
        )
        normalized = build_async_database_config(original).url
        alembic_config = Config()
        rendered = normalized.render_as_string(hide_password=False)
        alembic_config.set_main_option("sqlalchemy.url", rendered.replace("%", "%%"))
        restored = make_url(alembic_config.get_main_option("sqlalchemy.url"))
        self.assertEqual(restored.password, password)
        self.assertEqual(restored.drivername, "postgresql+asyncpg")

    def test_asyncpg_unsupported_channel_binding_is_explicitly_removed(self):
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            config = build_async_database_config(
                "postgresql+asyncpg://u:p@localhost/db?channel_binding=require"
            )
        self.assertNotIn("channel_binding", config.url.query)
        self.assertTrue(any("does not support" in str(item.message) for item in seen))

    def test_cloud_tls_cannot_be_disabled(self):
        for query in ("sslmode=disable", "sslmode=prefer", "ssl=disable"):
            with self.subTest(query=query), self.assertRaises(ValueError):
                build_async_database_config(
                    f"postgresql://u:p@ep-example.us-east-2.aws.neon.tech/neondb?{query}"
                )

    def test_neon_ssl_query_is_replaced_by_strict_context(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            config = build_async_database_config(
                "postgresql://u:p@ep-example.us-east-2.aws.neon.tech/neondb?ssl=verify-full"
            )
        self.assertIsInstance(config.connect_args["ssl"], ssl.SSLContext)
        self.assertTrue(config.connect_args["ssl"].check_hostname)
        self.assertNotIn("ssl", config.url.query)

    def test_unsupported_driver_is_rejected(self):
        with self.assertRaises(ValueError):
            build_async_database_config("postgresql+psycopg://u:p@localhost/db")

    def test_non_neon_sslmode_is_translated_for_asyncpg(self):
        disabled = build_async_database_config(
            "postgresql://u:p@localhost/db?sslmode=disable"
        )
        require = build_async_database_config(
            "postgresql://u:p@localhost/db?sslmode=require"
        )
        self.assertEqual(disabled.connect_args, {"ssl": False})
        self.assertEqual(require.connect_args, {"ssl": "require"})
        self.assertNotIn("sslmode", disabled.url.query)


if __name__ == "__main__":
    unittest.main(verbosity=2)
