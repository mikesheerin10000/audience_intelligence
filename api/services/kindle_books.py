from __future__ import annotations

import json
import logging
from copy import deepcopy
from datetime import timedelta

from api.helpers import _safe_query, _safe_write
from api.services.kindle_categories import (
    _book_categories_with_timeline,
    _normalize_book_categories,
    _tracking_category_from_normalized,
)
from api.utils.cache import TTLCache
from engine.corroboration import build_display_ai_digest

logger = logging.getLogger(__name__)

_corroboration_cache = TTLCache(ttl=timedelta(hours=6), max_items=500)


def _get_cached_corroboration(asin: str) -> dict[str, object] | None:
    return _corroboration_cache.get(asin)


def _set_cached_corroboration(asin: str, payload: dict[str, object] | None) -> None:
    _corroboration_cache.set(asin, payload or {})


def _merge_corroboration(
    current: dict[str, object] | None, instagram_payload: dict[str, object]
) -> dict[str, object]:
    from engine.triage import _merge_corroboration as _merge_source_payloads

    return _merge_source_payloads(
        deepcopy(current or {}),
        {"instagram": deepcopy(instagram_payload or {})},
    )


def _persist_instagram_corroboration(
    asin: str,
    instagram_payload: dict[str, object],
    current_corroboration: dict[str, object] | None = None,
) -> None:
    merged = _merge_corroboration(current_corroboration, instagram_payload)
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
        SET corroboration = %s::jsonb
        FROM latest
        WHERE da.id = latest.id
        """,
        [asin, json.dumps(merged)],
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
    tracking_category = _tracking_category_from_normalized(normalized_categories)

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
    if alert_corroboration is not None:
        corroboration = alert_corroboration
        _set_cached_corroboration(asin, corroboration)
    elif cached_corroboration is not None:
        corroboration = cached_corroboration
    else:
        corroboration = None

    return {
        "book": book,
        "categories": normalized_categories["categories"],
        "raw_categories": normalized_categories["raw_categories"],
        "category_note": normalized_categories["category_note"],
        "tracking_category": tracking_category,
        "ai_digest": build_display_ai_digest(
            str(book.get("title") or ""),
            str(book.get("author") or ""),
            corroboration,
            hidden_sources={"reddit"},
        ),
        "corroboration": corroboration,
        "alert": alert,
        "latest_snapshot": latest_snapshot.isoformat() if latest_snapshot else None,
    }


__all__ = [
    "_build_book_summary",
    "_get_cached_corroboration",
    "_merge_corroboration",
    "_persist_instagram_corroboration",
    "_set_cached_corroboration",
]
