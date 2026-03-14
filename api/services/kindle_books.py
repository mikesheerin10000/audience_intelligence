from __future__ import annotations

import json
import logging
import threading
from copy import deepcopy
from datetime import datetime, timedelta, timezone

from api.helpers import _safe_query, _safe_write
from api.services.kindle_categories import (
    _book_categories_with_timeline,
    _normalize_book_categories,
)

logger = logging.getLogger(__name__)

CORROBORATION_CACHE_TTL = timedelta(hours=6)
MAX_CORROBORATION_CACHE_ITEMS = 500
_corroboration_cache: dict[str, tuple[datetime, dict[str, object]]] = {}
_corroboration_cache_lock = threading.Lock()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _get_cached_corroboration(asin: str) -> dict[str, object] | None:
    with _corroboration_cache_lock:
        cached = _corroboration_cache.get(asin)
        if not cached:
            return None
        expires_at, payload = cached
        if expires_at <= _utcnow():
            _corroboration_cache.pop(asin, None)
            return None
        return deepcopy(payload)


def _set_cached_corroboration(asin: str, payload: dict[str, object] | None) -> None:
    with _corroboration_cache_lock:
        now = _utcnow()
        while _corroboration_cache:
            oldest_key = next(iter(_corroboration_cache))
            expires_at, _ = _corroboration_cache[oldest_key]
            if expires_at > now:
                break
            _corroboration_cache.pop(oldest_key, None)
        if asin in _corroboration_cache:
            _corroboration_cache.pop(asin, None)
        while len(_corroboration_cache) >= MAX_CORROBORATION_CACHE_ITEMS:
            oldest_key = next(iter(_corroboration_cache))
            _corroboration_cache.pop(oldest_key, None)
        _corroboration_cache[asin] = (
            now + CORROBORATION_CACHE_TTL,
            deepcopy(payload or {}),
        )


def _merge_corroboration(
    current: dict[str, object] | None, instagram_payload: dict[str, object]
) -> dict[str, object]:
    merged = deepcopy(current or {})
    merged["instagram"] = deepcopy(instagram_payload or {})
    return merged


def _persist_instagram_corroboration(
    asin: str, instagram_payload: dict[str, object]
) -> None:
    _safe_write(
        """
        WITH latest AS (
            SELECT id
            FROM discovery_alert
            WHERE source = 'kindle' AND source_ref->>'asin' = %s
            ORDER BY detected_date DESC
            LIMIT 1
        )
        UPDATE discovery_alert da
        SET corroboration = COALESCE(da.corroboration, '{}'::jsonb) || %s::jsonb
        FROM latest
        WHERE da.id = latest.id
        """,
        [asin, json.dumps({"instagram": instagram_payload})],
    )


def _build_book_summary(asin: str) -> dict[str, object] | None:
    existing_rows = _safe_query(
        """
        SELECT
            id,
            asin,
            title,
            author,
            price,
            kindle_unlimited,
            star_rating,
            review_count,
            note,
            note_updated_at
        FROM kindle_book
        WHERE asin = %s
        """,
        [asin],
    )
    if not existing_rows:
        return None
    book = existing_rows[0]
    book_id = book["id"]

    latest_rows = _safe_query(
        """
        SELECT MAX(snapshot_date) AS latest_snapshot
        FROM kindle_ranking
        WHERE book_id = %s AND bsr IS NOT NULL
        """,
        [book_id],
    )
    latest_snapshot = latest_rows[0]["latest_snapshot"] if latest_rows else None

    raw_categories = _book_categories_with_timeline(book_id)
    normalized_categories = _normalize_book_categories(raw_categories)

    alert_rows = _safe_query(
        """
        SELECT id, status, topic_id, corroboration
        FROM discovery_alert
        WHERE source = 'kindle' AND source_ref->>'asin' = %s
        ORDER BY detected_date DESC
        LIMIT 1
        """,
        [asin],
    )
    alert = None
    alert_corroboration = None
    if alert_rows:
        alert = {
            "id": alert_rows[0]["id"],
            "status": alert_rows[0]["status"],
            "topic_id": alert_rows[0]["topic_id"],
        }
        if isinstance(alert_rows[0].get("corroboration"), dict):
            alert_corroboration = alert_rows[0]["corroboration"]

    cached_corroboration = _get_cached_corroboration(asin)
    if cached_corroboration is not None:
        corroboration = cached_corroboration
    elif alert_corroboration is not None:
        corroboration = alert_corroboration
        _set_cached_corroboration(asin, corroboration)
    else:
        corroboration = None

    return {
        "book": book,
        "categories": normalized_categories["categories"],
        "raw_categories": normalized_categories["raw_categories"],
        "category_note": normalized_categories["category_note"],
        "corroboration": corroboration,
        "alert": alert,
        "latest_snapshot": latest_snapshot.isoformat() if latest_snapshot else None,
    }


build_book_summary = _build_book_summary

__all__ = [
    "_build_book_summary",
    "_get_cached_corroboration",
    "_merge_corroboration",
    "_persist_instagram_corroboration",
    "_set_cached_corroboration",
    "build_book_summary",
]
