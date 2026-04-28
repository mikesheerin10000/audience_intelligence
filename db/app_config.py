from __future__ import annotations

import json
import logging
import threading
from datetime import date, datetime, timezone
from typing import Any

from db.connection import execute_query, execute_write

logger = logging.getLogger(__name__)

KINDLE_KEEPA_LAST_SUCCESS_KEY = "kindle_keepa_last_success"
KINDLE_KEEPA_RESUME_KEY = "kindle_keepa_resume"
NIGHTLY_JOB_SUCCESS_PREFIX = "nightly_job_success:"
_table_ensured = False
_table_ensure_lock = threading.Lock()


def _json_default(value: Any) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def ensure_app_config_table() -> None:
    global _table_ensured
    if _table_ensured:
        return
    with _table_ensure_lock:
        if _table_ensured:
            return
        execute_write(
            """
            CREATE TABLE IF NOT EXISTS app_config (
                config_key TEXT PRIMARY KEY,
                config_value TEXT NOT NULL,
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
            """
        )
        _table_ensured = True


def set_json_config(config_key: str, payload: dict[str, Any]) -> None:
    ensure_app_config_table()
    execute_write(
        """
        INSERT INTO app_config (config_key, config_value, updated_at)
        VALUES (%s, %s, NOW())
        ON CONFLICT (config_key) DO UPDATE SET
            config_value = EXCLUDED.config_value,
            updated_at = NOW()
        """,
        [config_key, json.dumps(payload, default=_json_default)],
    )


def get_json_config(config_key: str) -> dict[str, Any] | None:
    try:
        ensure_app_config_table()
        rows = execute_query(
            "SELECT config_value FROM app_config WHERE config_key = %s LIMIT 1",
            [config_key],
        )
    except Exception:
        logger.exception("Unable to load app_config key '%s'", config_key)
        return None

    if not rows:
        return None

    raw = rows[0].get("config_value")
    if raw is None:
        return None

    if isinstance(raw, dict):
        return raw

    try:
        parsed = json.loads(str(raw))
    except (TypeError, json.JSONDecodeError):
        logger.warning("Invalid JSON stored in app_config for key '%s'", config_key)
        return None

    return parsed if isinstance(parsed, dict) else None


def record_kindle_keepa_success(
    scan_date: date,
    source: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    payload: dict[str, Any] = {
        "last_success_date": scan_date.isoformat(),
        "last_success_at": datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
        "source": source,
    }
    if metadata:
        payload["metadata"] = metadata
    set_json_config(KINDLE_KEEPA_LAST_SUCCESS_KEY, payload)


def get_kindle_keepa_last_success_date() -> str | None:
    payload = get_json_config(KINDLE_KEEPA_LAST_SUCCESS_KEY)
    if not payload:
        return None

    by_date = payload.get("last_success_date")
    if isinstance(by_date, str) and by_date:
        return by_date[:10]

    by_ts = payload.get("last_success_at")
    if isinstance(by_ts, str) and len(by_ts) >= 10:
        return by_ts[:10]

    return None


def nightly_job_success_key(job: str) -> str:
    return f"{NIGHTLY_JOB_SUCCESS_PREFIX}{job}"


def record_nightly_job_success(
    job: str,
    *,
    target_date: date,
    result: dict[str, Any] | None = None,
) -> None:
    payload: dict[str, Any] = {
        "job": job,
        "target_date": target_date.isoformat(),
        "last_success_at": datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
    }
    if result is not None:
        payload["result"] = result
    set_json_config(nightly_job_success_key(job), payload)


def count_tracked_kindle_rows(scan_date: date) -> int:
    rows = execute_query(
        """
        SELECT COUNT(*) AS cnt
        FROM kindle_ranking kr
        JOIN kindle_category kc ON kc.id = kr.category_id
        WHERE kc.tracked = TRUE AND kr.snapshot_date = %s
        """,
        [scan_date],
    )
    if not rows:
        return 0
    return int(rows[0].get("cnt") or 0)


def record_kindle_keepa_resume_state(
    *,
    scan_date: date,
    remaining_categories: list[dict[str, Any]],
    top_n: int,
    today_only: bool,
    force: bool,
    reason: str,
    rows_written: int,
    categories_scanned: int,
    tokens_left: int | None = None,
    refill_in_minutes: int | None = None,
) -> None:
    payload: dict[str, Any] = {
        "scan_date": scan_date.isoformat(),
        "remaining_categories": remaining_categories,
        "top_n": top_n,
        "today_only": today_only,
        "force": force,
        "reason": reason,
        "rows_written": rows_written,
        "categories_scanned": categories_scanned,
        "updated_at": datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
    }
    if tokens_left is not None:
        payload["tokens_left"] = tokens_left
    if refill_in_minutes is not None:
        payload["refill_in_minutes"] = refill_in_minutes
    set_json_config(KINDLE_KEEPA_RESUME_KEY, payload)


def get_kindle_keepa_resume_state(
    scan_date: date | None = None,
) -> dict[str, Any] | None:
    payload = get_json_config(KINDLE_KEEPA_RESUME_KEY)
    if not payload:
        return None
    if scan_date is not None:
        expected_date = scan_date.isoformat()
        stored_date = payload.get("scan_date")
        if stored_date != expected_date:
            return None
    return payload


def clear_kindle_keepa_resume_state(scan_date: date | None = None) -> None:
    if scan_date is not None:
        payload = get_json_config(KINDLE_KEEPA_RESUME_KEY)
        if not payload or payload.get("scan_date") != scan_date.isoformat():
            return
    ensure_app_config_table()
    execute_write(
        "DELETE FROM app_config WHERE config_key = %s",
        [KINDLE_KEEPA_RESUME_KEY],
    )
