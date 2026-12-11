"""Focused safety checks for temporary manual-QA setup tooling."""

import unittest

from sqlalchemy.engine import make_url

from test_support.manual_qa_safety import (
    resolve_manual_qa_database_url,
    validate_manual_qa_redis_url,
    verify_manual_qa_database,
)


class ManualQASafetyTests(unittest.TestCase):
    def setUp(self):
        self.source = make_url("postgresql+asyncpg://tester:secret@127.0.0.1:5432/sqms_local")

    def test_explicit_disposable_target_replaces_development_database(self):
        result = resolve_manual_qa_database_url(self.source, "sqms_test_manual_acceptance_20261211")
        self.assertEqual(result.database, "sqms_test_manual_acceptance_20261211")
        self.assertEqual(result.host, "127.0.0.1")

    def test_missing_or_malformed_target_fails_closed(self):
        for name in (None, "", "sqms_local", "manual_qa", "sqms_test_x", " sqms_test_manual_qa"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                resolve_manual_qa_database_url(self.source, name)

    def test_protected_database_names_and_prefixes_are_rejected(self):
        names = (
            "sqms_test_qa_20261201",
            "sqms_test_qa_retained",
            "sqms_test_stage12_1_20261203_f84b",
            "sqms_test_stage114_final_20261202",
            "sqms_test_codex_20261130",
            "sqms_test_perf_20261202",
            "sqms_test_stage12_2_evidence",
        )
        for name in names:
            with self.subTest(name=name), self.assertRaises(ValueError):
                resolve_manual_qa_database_url(self.source, name)

    def test_remote_postgresql_fails_closed(self):
        remote = make_url("postgresql+asyncpg://tester:secret@example.invalid:5432/sqms_local")
        with self.assertRaises(ValueError):
            resolve_manual_qa_database_url(remote, "sqms_test_manual_qa_20261211")

    def test_connected_database_must_match_explicit_target(self):
        verify_manual_qa_database("sqms_test_manual_qa_20261211", "sqms_test_manual_qa_20261211")
        with self.assertRaises(RuntimeError):
            verify_manual_qa_database("sqms_local", "sqms_test_manual_qa_20261211")

    def test_redis_requires_explicit_nondefault_loopback_database(self):
        self.assertEqual(validate_manual_qa_redis_url("redis://127.0.0.1:6379/14").database, "14")
        for value in (None, "redis://127.0.0.1:6379/0", "redis://example.invalid:6379/14", "redis://u:p@127.0.0.1:6379/14"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_manual_qa_redis_url(value)


if __name__ == "__main__":
    unittest.main(verbosity=2)
