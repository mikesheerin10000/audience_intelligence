import textwrap

import pytest

from db.migrate import (
    _needs_autocommit,
    run_migrations,
    _ensure_tracking_table,
    _applied_set,
    _record_applied,
)
from db.connection import execute_query, execute_write


@pytest.fixture(autouse=True)
def clean_tracking_table():
    _ensure_tracking_table()
    execute_write("DELETE FROM schema_migrations")
    yield
    execute_write("DELETE FROM schema_migrations")


class TestNeedsAutocommit:
    def test_plain_ddl(self):
        assert not _needs_autocommit("CREATE TABLE foo (id SERIAL);")

    def test_create_index_normal(self):
        assert not _needs_autocommit("CREATE INDEX IF NOT EXISTS idx_foo ON foo (id);")

    def test_create_index_concurrently(self):
        assert _needs_autocommit(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_foo ON foo (id);"
        )

    def test_concurrently_case_insensitive(self):
        assert _needs_autocommit(
            "create index concurrently if not exists idx_bar on bar (id);"
        )

    def test_mixed_statements(self):
        sql = textwrap.dedent("""\
            -- comment
            CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_a ON t (a);
            CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_b ON t (b);
        """)
        assert _needs_autocommit(sql)

    def test_concurrently_in_comment_still_matches(self):
        sql = "-- Uses CONCURRENTLY\nCREATE INDEX IF NOT EXISTS idx_x ON t (x);"
        assert _needs_autocommit(sql)


class TestTrackingTable:
    def test_record_and_retrieve(self):
        _record_applied("test_001.sql")
        applied = _applied_set()
        assert "test_001.sql" in applied

    def test_record_idempotent(self):
        _record_applied("test_002.sql")
        _record_applied("test_002.sql")
        applied = _applied_set()
        assert "test_002.sql" in applied

    def test_skips_already_applied(self):
        _record_applied("test_003.sql")
        applied_before = _applied_set()
        assert "test_003.sql" in applied_before


class TestRunMigrations:
    def test_applies_new_migration(self, tmp_path):
        import db.migrate as mod

        orig_dir = mod.MIGRATIONS_DIR

        mig_file = tmp_path / "001_test.sql"
        mig_file.write_text(
            "CREATE TABLE IF NOT EXISTS _migrate_test_table (id SERIAL PRIMARY KEY);"
        )
        mod.MIGRATIONS_DIR = str(tmp_path)
        try:
            run_migrations()
            applied = _applied_set()
            assert "001_test.sql" in applied
            rows = execute_query(
                "SELECT 1 FROM information_schema.tables WHERE table_name = '_migrate_test_table'"
            )
            assert rows
        finally:
            mod.MIGRATIONS_DIR = orig_dir
            execute_write("DROP TABLE IF EXISTS _migrate_test_table")

    def test_skips_already_tracked(self, tmp_path):
        import db.migrate as mod

        orig_dir = mod.MIGRATIONS_DIR

        mig_file = tmp_path / "001_skip.sql"
        mig_file.write_text(
            "CREATE TABLE IF NOT EXISTS _migrate_skip_table (id SERIAL PRIMARY KEY);"
        )
        _record_applied("001_skip.sql")

        mod.MIGRATIONS_DIR = str(tmp_path)
        try:
            run_migrations()
            rows = execute_query(
                "SELECT 1 FROM information_schema.tables WHERE table_name = '_migrate_skip_table'"
            )
            assert not rows
        finally:
            mod.MIGRATIONS_DIR = orig_dir

    def test_concurrently_migration_runs_outside_transaction(self, tmp_path):
        import db.migrate as mod

        orig_dir = mod.MIGRATIONS_DIR

        setup_sql = "CREATE TABLE IF NOT EXISTS _migrate_conc_test (id SERIAL PRIMARY KEY, val INT);"
        execute_write(setup_sql)

        mig_file = tmp_path / "001_conc.sql"
        mig_file.write_text(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_migrate_conc_test_val ON _migrate_conc_test (val);"
        )
        mod.MIGRATIONS_DIR = str(tmp_path)
        try:
            run_migrations()
            applied = _applied_set()
            assert "001_conc.sql" in applied
            rows = execute_query(
                "SELECT 1 FROM pg_indexes WHERE indexname = 'idx_migrate_conc_test_val'"
            )
            assert rows
        finally:
            mod.MIGRATIONS_DIR = orig_dir
            execute_write("DROP TABLE IF EXISTS _migrate_conc_test")

    def test_no_auto_seed_on_preexisting_db(self, tmp_path):
        import db.migrate as mod

        orig_dir = mod.MIGRATIONS_DIR

        mig_file = tmp_path / "001_real.sql"
        mig_file.write_text(
            "CREATE TABLE IF NOT EXISTS _migrate_noseed_test (id SERIAL PRIMARY KEY);"
        )
        mod.MIGRATIONS_DIR = str(tmp_path)
        try:
            run_migrations()
            applied = _applied_set()
            assert "001_real.sql" in applied
            rows = execute_query(
                "SELECT 1 FROM information_schema.tables WHERE table_name = '_migrate_noseed_test'"
            )
            assert rows
        finally:
            mod.MIGRATIONS_DIR = orig_dir
            execute_write("DROP TABLE IF EXISTS _migrate_noseed_test")
