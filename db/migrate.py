from __future__ import annotations

import glob
import logging
import os
import sys

from db.connection import execute_query, execute_write, get_cursor

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = os.path.join(os.path.dirname(__file__), "migrations")

_BOOTSTRAP_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    filename TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ DEFAULT NOW()
);
"""


def _ensure_tracking_table():
    with get_cursor(commit=True) as cur:
        cur.execute(_BOOTSTRAP_SQL)


def _applied_set() -> set[str]:
    rows = execute_query("SELECT filename FROM schema_migrations")
    return {r["filename"] for r in rows}


def _is_preexisting_db() -> bool:
    try:
        rows = execute_query(
            "SELECT 1 FROM information_schema.tables WHERE table_name = 'app_config' LIMIT 1"
        )
        return bool(rows)
    except Exception:
        return False


def run_migrations():
    _ensure_tracking_table()
    applied = _applied_set()

    migration_files = sorted(glob.glob(os.path.join(MIGRATIONS_DIR, "*.sql")))
    if not migration_files:
        logger.info("No migration files found.")
        return

    if not applied and _is_preexisting_db():
        logger.info("Pre-existing database detected. Seeding migration tracking table.")
        seed_existing()
        applied = _applied_set()

    newly_applied = 0
    for filepath in migration_files:
        filename = os.path.basename(filepath)
        if filename in applied:
            continue

        logger.info("Applying %s ...", filename)
        with open(filepath, encoding="utf-8") as f:
            sql = f.read()

        with get_cursor(commit=True) as cur:
            cur.execute(sql)
            cur.execute(
                "INSERT INTO schema_migrations (filename) VALUES (%s) ON CONFLICT DO NOTHING",
                [filename],
            )
        newly_applied += 1

    if newly_applied:
        logger.info("Applied %d new migration(s).", newly_applied)
    else:
        logger.info("All migrations already applied.")


def seed_existing():
    _ensure_tracking_table()
    applied = _applied_set()
    migration_files = sorted(glob.glob(os.path.join(MIGRATIONS_DIR, "*.sql")))
    seeded = 0
    for filepath in migration_files:
        filename = os.path.basename(filepath)
        if filename not in applied:
            execute_write(
                "INSERT INTO schema_migrations (filename) VALUES (%s) ON CONFLICT DO NOTHING",
                [filename],
            )
            seeded += 1
    if seeded:
        logger.info("Seeded %d existing migration(s) into tracking table.", seeded)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if len(sys.argv) > 1 and sys.argv[1] == "--seed":
        seed_existing()
    else:
        run_migrations()
