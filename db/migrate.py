from __future__ import annotations

import glob
import logging
import os
import re

from db.connection import execute_query, get_cursor

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = os.path.join(os.path.dirname(__file__), "migrations")

_BOOTSTRAP_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    filename TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ DEFAULT NOW()
);
"""

_CONCURRENTLY_RE = re.compile(r"\bCONCURRENTLY\b", re.IGNORECASE)


def _ensure_tracking_table():
    with get_cursor(commit=True) as cur:
        cur.execute(_BOOTSTRAP_SQL)


def _applied_set() -> set[str]:
    rows = execute_query("SELECT filename FROM schema_migrations")
    return {r["filename"] for r in rows}


def _needs_autocommit(sql: str) -> bool:
    return bool(_CONCURRENTLY_RE.search(sql))


def _apply_autocommit(sql: str):
    import psycopg2

    from config.settings import DATABASE_URL

    conn = psycopg2.connect(DATABASE_URL)
    try:
        conn.autocommit = True
        cur = conn.cursor()
        for stmt in sql.split(";"):
            stmt = stmt.strip()
            if stmt and not stmt.startswith("--"):
                cur.execute(stmt)
        cur.close()
    finally:
        conn.close()


def _apply_transactional(sql: str):
    with get_cursor(commit=True) as cur:
        cur.execute(sql)


def _record_applied(filename: str):
    with get_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO schema_migrations (filename) VALUES (%s) ON CONFLICT DO NOTHING",
            [filename],
        )


def run_migrations():
    _ensure_tracking_table()
    applied = _applied_set()

    migration_files = sorted(glob.glob(os.path.join(MIGRATIONS_DIR, "*.sql")))
    if not migration_files:
        logger.info("No migration files found.")
        return

    newly_applied = 0
    for filepath in migration_files:
        filename = os.path.basename(filepath)
        if filename in applied:
            continue

        logger.info("Applying %s ...", filename)
        with open(filepath, encoding="utf-8") as f:
            sql = f.read()

        if _needs_autocommit(sql):
            logger.info("  (autocommit mode — contains CONCURRENTLY)")
            _apply_autocommit(sql)
        else:
            _apply_transactional(sql)

        _record_applied(filename)
        newly_applied += 1

    if newly_applied:
        logger.info("Applied %d new migration(s).", newly_applied)
    else:
        logger.info("All migrations already applied.")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    run_migrations()
