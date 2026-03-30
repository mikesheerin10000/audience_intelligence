from __future__ import annotations

import random
import time

from ensembledata.api.errors import (
    STATUS_429_RATE_LIMIT_EXCEEDED,
    STATUS_495_UNITS_DEPLETED,
)

from db.connection import execute_query

ENSEMBLEDATA_RATE_LIMIT_CODES = {
    STATUS_429_RATE_LIMIT_EXCEEDED,
    STATUS_495_UNITS_DEPLETED,
}


def ed_sleep(base: float = 1.0) -> None:
    time.sleep(base + random.uniform(0, 0.5))


def ensembledata_status_code(exc: Exception | None) -> int | None:
    if exc is None:
        return None

    for attr in ("status_code", "code"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value

    for arg in getattr(exc, "args", ()):
        if isinstance(arg, int):
            return arg
        if isinstance(arg, (tuple, list)) and arg and isinstance(arg[0], int):
            return arg[0]

    return None


def is_ensembledata_rate_limited(exc: Exception | None) -> bool:
    status_code = ensembledata_status_code(exc)
    return status_code in ENSEMBLEDATA_RATE_LIMIT_CODES


def classify_ensembledata_failure(exc: Exception | None) -> str:
    return "rate_limited" if is_ensembledata_rate_limited(exc) else "error"


def already_fetched_today(
    table: str, group_id: int, snapshot_date, expected_hashtags=None
) -> bool:
    rows = execute_query(
        f"SELECT DISTINCT hashtag FROM {table} WHERE group_id = %s AND snapshot_date = %s",
        (group_id, snapshot_date),
    )
    if not rows:
        return False
    if expected_hashtags is None:
        return True
    fetched = {r["hashtag"] for r in rows}
    return all(h in fetched for h in expected_hashtags)


def keyword_already_fetched_today(table: str, topic_id: int, snapshot_date) -> bool:
    rows = execute_query(
        f"SELECT 1 FROM {table} WHERE topic_id = %s AND snapshot_date = %s LIMIT 1",
        (topic_id, snapshot_date),
    )
    return bool(rows)
