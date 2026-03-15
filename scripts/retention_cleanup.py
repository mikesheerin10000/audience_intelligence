from __future__ import annotations

import argparse
import logging
import sys

import psycopg2

from db.connection import execute_query, get_cursor

logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")
logger = logging.getLogger(__name__)

TABLES = [
    ("signal_snapshot", "snapshot_date"),
    ("reddit_snapshot", "snapshot_date"),
    ("tiktok_hashtag_daily", "snapshot_date"),
    ("tiktok_post", "post_date"),
    ("tiktok_keyword_daily", "snapshot_date"),
    ("instagram_hashtag_daily", "snapshot_date"),
    ("instagram_keyword_daily", "snapshot_date"),
]

ALLOWED_TABLES = {(t, c) for t, c in TABLES}


def count_old_rows(table: str, date_col: str, days: int) -> int:
    assert (table, date_col) in ALLOWED_TABLES, (
        f"Disallowed table/column: {table}.{date_col}"
    )
    rows = execute_query(
        f"SELECT COUNT(*) AS n FROM {table} WHERE {date_col} < CURRENT_DATE - %s",
        [days],
    )
    return int(rows[0]["n"]) if rows else 0


def delete_old_rows(table: str, date_col: str, days: int) -> int:
    assert (table, date_col) in ALLOWED_TABLES, (
        f"Disallowed table/column: {table}.{date_col}"
    )
    with get_cursor(commit=True) as cur:
        cur.execute(f"DELETE FROM {table} WHERE {date_col} < CURRENT_DATE - %s", [days])
        return cur.rowcount


def main():
    parser = argparse.ArgumentParser(description="Clean up old data rows")
    parser.add_argument(
        "--days",
        type=int,
        default=365,
        help="Delete rows older than this many days (default: 365)",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Actually delete rows. Without this flag, only counts are shown.",
    )
    args = parser.parse_args()

    if args.days < 30:
        logger.error("--days must be at least 30 to prevent accidental data loss")
        sys.exit(1)

    logger.info(
        "Retention cleanup: rows older than %d days (%s)",
        args.days,
        "EXECUTE mode" if args.execute else "DRY RUN",
    )

    total = 0
    for table, date_col in TABLES:
        try:
            count = count_old_rows(table, date_col, args.days)
        except psycopg2.errors.UndefinedTable:
            logger.info("  %-30s  (table does not exist, skipping)", table)
            continue
        except Exception as exc:
            logger.error("  %-30s  error: %s", table, exc)
            continue

        if count == 0:
            logger.info("  %-30s  0 rows to delete", table)
            continue

        if args.execute:
            deleted = delete_old_rows(table, date_col, args.days)
            logger.info("  %-30s  %d rows deleted", table, deleted)
            total += deleted
        else:
            logger.info("  %-30s  %d rows would be deleted", table, count)
            total += count

    verb = "deleted" if args.execute else "would be deleted"
    logger.info("Total: %d rows %s", total, verb)


if __name__ == "__main__":
    main()
