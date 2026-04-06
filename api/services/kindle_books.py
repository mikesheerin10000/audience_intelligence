from __future__ import annotations

import json
import logging
from copy import deepcopy
from datetime import timedelta

from api.helpers import _safe_query, _safe_write
from api.services import kindle_categories as kindle_categories_service
from api.services.kindle_categories import (
    _book_categories_with_timeline,
    _normalize_book_categories,
    _tracking_category_from_normalized,
)
from api.utils.cache import TTLCache
from engine.corroboration import build_display_ai_digest

logger = logging.getLogger(__name__)

_corroboration_cache = TTLCache(ttl=timedelta(hours=6), max_items=500)
_GENERIC_KINDLE_ALERT_CATEGORIES = {"kindle store", "books"}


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


def _normalize_alert_dict(value) -> dict[str, object]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _normalize_alert_category_name(
    value: object, *, allow_generic: bool = False
) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = " ".join(value.split())
    if not normalized:
        return None
    if not allow_generic and normalized.lower() in _GENERIC_KINDLE_ALERT_CATEGORIES:
        return None
    return normalized


def _coerce_alert_book_id(value: object) -> int | None:
    try:
        if value is None or value == "":
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def _alert_book_id_and_asin(
    row: dict[str, object],
) -> tuple[int | None, str | None]:
    source_ref = _normalize_alert_dict(row.get("source_ref"))
    book_id = _coerce_alert_book_id(row.get("book_id"))
    if book_id is None:
        book_id = _coerce_alert_book_id(source_ref.get("book_id"))
    asin = str(row.get("asin") or source_ref.get("asin") or "").strip() or None
    return book_id, asin


def _stored_display_categories_for_book_ids(
    book_ids: list[int],
) -> dict[int, str | None]:
    deduped_book_ids = list(
        dict.fromkeys(int(book_id) for book_id in book_ids if book_id)
    )
    if not deduped_book_ids:
        return {}

    rows = _safe_query(
        """
        SELECT id, display_category
        FROM kindle_book
        WHERE id = ANY(%s)
        """,
        [deduped_book_ids],
    )
    resolved = {
        int(row["id"]): _normalize_alert_category_name(row.get("display_category"))
        for row in rows
    }
    return {book_id: resolved.get(book_id) for book_id in deduped_book_ids}


def apply_kindle_alert_categories(
    rows: list[dict[str, object]],
) -> list[dict[str, object]]:
    if not rows:
        return rows

    book_ids: set[int] = set()
    alert_refs: list[
        tuple[dict[str, object], int | None, str | None, dict[str, object], str | None]
    ] = []

    for row in rows:
        book_id, asin = _alert_book_id_and_asin(row)
        details = _normalize_alert_dict(row.get("details"))
        normalized_category = (
            _normalize_alert_category_name(row.get("category"))
            or _normalize_alert_category_name(row.get("tracking_category"))
            or _normalize_alert_category_name(details.get("tracking_category"))
            or _normalize_alert_category_name(row.get("category_name"))
            or _normalize_alert_category_name(details.get("category_name"))
        )
        alert_refs.append((row, book_id, asin, details, normalized_category))
        if str(row.get("source") or "") != "kindle":
            continue
        if book_id is not None and normalized_category is None:
            book_ids.add(book_id)

    resolved_book_ids = sorted(book_ids)
    stored_display_categories = _stored_display_categories_for_book_ids(
        resolved_book_ids
    )
    tracking_fallback_book_ids = [
        book_id
        for book_id in resolved_book_ids
        if stored_display_categories.get(book_id) is None
    ]
    tracking_categories = (
        kindle_categories_service._tracked_category_names_for_book_ids(
            tracking_fallback_book_ids
        )
        if tracking_fallback_book_ids
        else {}
    )

    for row, book_id, asin, details, normalized_category in alert_refs:
        source = str(row.get("source") or "")
        if source != "kindle":
            category = _normalize_alert_category_name(
                row.get("category"), allow_generic=True
            )
            if category:
                row["category"] = category
            elif "category" in row and row.get("category") in ("", None):
                row.pop("category", None)
            continue

        resolved_book_id = book_id
        if resolved_book_id is not None:
            row["book_id"] = resolved_book_id
        if asin and not row.get("asin"):
            row["asin"] = asin

        normalized_category = (
            normalized_category
            or (
                stored_display_categories.get(resolved_book_id)
                if resolved_book_id
                else None
            )
            or _normalize_alert_category_name(
                tracking_categories.get(resolved_book_id) if resolved_book_id else None
            )
        )

        if normalized_category:
            row["category"] = normalized_category
        else:
            row.pop("category", None)

    return rows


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
            display_category,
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
    tracking_category = _normalize_alert_category_name(
        book.get("display_category")
    ) or _tracking_category_from_normalized(normalized_categories)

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
    "apply_kindle_alert_categories",
    "_build_book_summary",
    "_get_cached_corroboration",
    "_merge_corroboration",
    "_persist_instagram_corroboration",
    "_set_cached_corroboration",
]
