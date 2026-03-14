from __future__ import annotations

import random
import time

from db.connection import execute_query


def ed_sleep(base: float = 1.0) -> None:
    time.sleep(base + random.uniform(0, 0.5))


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
