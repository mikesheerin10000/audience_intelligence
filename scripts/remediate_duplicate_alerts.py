from __future__ import annotations

import argparse
import json
from typing import Any

from db.connection import execute_query, execute_write
from engine.base_detector import (
    KINDLE_ALERT_COOLDOWN_DAYS,
    TIKTOK_BOOK_ALERT_COOLDOWN_DAYS,
)

if KINDLE_ALERT_COOLDOWN_DAYS != TIKTOK_BOOK_ALERT_COOLDOWN_DAYS:
    raise ValueError("Duplicate alert remediation expects one shared cooldown window")

ALERT_COOLDOWN_DAYS = KINDLE_ALERT_COOLDOWN_DAYS
ALERT_COOLDOWN_INTERVAL_SQL = f"INTERVAL '{ALERT_COOLDOWN_DAYS} days'"

DUPLICATE_ALERT_CANDIDATES_SQL = f"""
WITH duplicate_candidates AS (
    SELECT
        older.id,
        newer.id AS keeper_id,
        older.source,
        older.subject_title,
        older.subject_author,
        older.spike_metric,
        older.detected_date,
        newer.detected_date AS keeper_detected_date,
        older.corroboration_score,
        newer.corroboration_score AS keeper_corroboration_score,
        older.created_at,
        newer.created_at AS keeper_created_at
    FROM discovery_alert older
    JOIN discovery_alert newer
      ON newer.source = older.source
     AND newer.subject_type = older.subject_type
     AND COALESCE(newer.spike_metric, '') = COALESCE(older.spike_metric, '')
     AND newer.status IN ('new', 'promoted')
     AND newer.detected_date >= older.detected_date
     AND newer.detected_date <= older.detected_date + {ALERT_COOLDOWN_INTERVAL_SQL}
     AND (
        newer.detected_date > older.detected_date
        OR (
            newer.detected_date = older.detected_date
            AND newer.updated_at > older.updated_at
        )
        OR (
            newer.detected_date = older.detected_date
            AND newer.updated_at = older.updated_at
            AND newer.id > older.id
        )
     )
     AND (
        (
            older.source = 'tiktok_book'
            AND older.subject_type = 'book'
            AND TRIM(LOWER(REGEXP_REPLACE(newer.subject_title, '\\s+', ' ', 'g')))
                = TRIM(LOWER(REGEXP_REPLACE(older.subject_title, '\\s+', ' ', 'g')))
            AND TRIM(LOWER(REGEXP_REPLACE(COALESCE(newer.subject_author, ''), '\\s+', ' ', 'g')))
                = TRIM(LOWER(REGEXP_REPLACE(COALESCE(older.subject_author, ''), '\\s+', ' ', 'g')))
        )
        OR (
            older.source = 'kindle'
            AND older.subject_type = 'book'
            AND older.source_ref->>'asin' IS NOT NULL
            AND newer.source_ref->>'asin' = older.source_ref->>'asin'
        )
     )
    WHERE older.status = 'new'
      AND older.source IN ('tiktok_book', 'kindle')
),
chosen_candidates AS (
    SELECT DISTINCT ON (id) *
    FROM duplicate_candidates
    ORDER BY id, keeper_detected_date DESC, keeper_id DESC
)
SELECT *
FROM chosen_candidates
"""


def _candidate_sql(*, with_limit: bool = False) -> str:
    if with_limit:
        return f"{DUPLICATE_ALERT_CANDIDATES_SQL}\nORDER BY source, subject_title, detected_date, id\nLIMIT %s"
    return DUPLICATE_ALERT_CANDIDATES_SQL


def find_duplicate_alerts(limit: int | None = None) -> list[dict[str, Any]]:
    params = [limit] if limit is not None else None
    rows = execute_query(_candidate_sql(with_limit=limit is not None), params)
    return [dict(row) for row in rows]


def archive_duplicate_alerts() -> list[dict[str, Any]]:
    rows = execute_write(
        f"""
        WITH duplicate_rows AS (
            {_candidate_sql()}
        )
        UPDATE discovery_alert da
        SET status = 'archived',
            details = jsonb_set(
                COALESCE(da.details, '{{}}'::jsonb),
                '{{archived_duplicate}}',
                jsonb_build_object(
                    'reason', 'cooldown_duplicate',
                    'keeper_alert_id', duplicate_rows.keeper_id,
                    'archived_at', NOW()
                ),
                true
            ),
            updated_at = NOW()
        FROM duplicate_rows
        WHERE da.id = duplicate_rows.id
        RETURNING
            da.id,
            duplicate_rows.keeper_id,
            da.source,
            da.subject_title,
            da.subject_author,
            da.spike_metric,
            da.detected_date,
            duplicate_rows.keeper_detected_date,
            da.status
        """
    )
    return [dict(row) for row in rows]


def remediate_duplicate_alerts(
    *, apply: bool = False, dry_run_limit: int | None = None
) -> dict[str, int | str]:
    if apply and dry_run_limit is not None:
        raise ValueError("--dry-run-limit is only valid without --apply")

    candidates = find_duplicate_alerts(limit=None if apply else dry_run_limit)
    if not apply:
        return {
            "mode": "dry-run",
            "candidate_count": len(candidates),
            "archived_count": 0,
        }

    archived = archive_duplicate_alerts()
    return {
        "mode": "apply",
        "candidate_count": len(candidates),
        "archived_count": len(archived),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Archive older Review Queue alert rows repeated within the cooldown window."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Archive duplicate candidates. Without this flag, only prints a dry-run summary.",
    )
    parser.add_argument(
        "--dry-run-limit",
        type=int,
        default=None,
        help="Limit dry-run candidate output. Not valid with --apply.",
    )
    args = parser.parse_args()
    if args.apply and args.dry_run_limit is not None:
        parser.error("--dry-run-limit is only valid without --apply")

    candidates = find_duplicate_alerts(limit=None if args.apply else args.dry_run_limit)
    payload: dict[str, Any] = {
        "mode": "apply" if args.apply else "dry-run",
        "candidate_count": len(candidates),
        "candidates": candidates[:50],
    }
    if args.apply:
        archived = archive_duplicate_alerts()
        payload["archived_count"] = len(archived)
        payload["archived"] = archived[:50]
    else:
        payload["archived_count"] = 0

    print(json.dumps(payload, default=str, indent=2))


if __name__ == "__main__":
    main()
