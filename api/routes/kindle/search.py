from __future__ import annotations

from fastapi import Query

from api.helpers import _safe_query, escape_like
from api.services.keepa_search import search_keepa_books
from api.services.kindle_categories import _tracking_categories_for_book_ids

from .router import router


@router.get("/api/kindle/search")
def kindle_search(
    q: str = Query("", min_length=1),
    limit: int = Query(20, ge=1, le=100),
):
    term = f"%{escape_like(q)}%"
    kindle_rows = _safe_query(
        """
        SELECT
            kb.id AS book_id,
            kb.asin,
            kb.title,
            kb.author,
            kb.display_category,
            kb.kindle_unlimited,
            la.id AS alert_id,
            la.status AS alert_status,
            la.detected_date,
            la.bsr_current,
            la.bsr_improvement,
            la.topic_id AS alert_topic_id,
            tw.is_active AS watchlist_active
        FROM kindle_book kb
        LEFT JOIN (
            SELECT DISTINCT ON (source_ref->>'asin')
                   id, status, detected_date,
                   current_value AS bsr_current,
                   improvement AS bsr_improvement,
                   topic_id,
                   source_ref->>'asin' AS asin
            FROM discovery_alert
            WHERE source = 'kindle'
            ORDER BY source_ref->>'asin', detected_date DESC
        ) la ON la.asin = kb.asin
        LEFT JOIN topic_watchlist tw
            ON tw.topic_id = la.topic_id AND la.topic_id IS NOT NULL
        WHERE kb.title ILIKE %s ESCAPE '\\'
           OR kb.author ILIKE %s ESCAPE '\\'
           OR kb.asin ILIKE %s ESCAPE '\\'
        ORDER BY la.detected_date DESC NULLS LAST, kb.title ASC
        LIMIT %s
        """,
        [term, term, term, limit],
    )

    missing_display_category_book_ids = [
        int(row["book_id"])
        for row in kindle_rows
        if row.get("book_id") is not None
        and not str(row.get("display_category") or "").strip()
    ]
    tracking_categories = (
        _tracking_categories_for_book_ids(missing_display_category_book_ids)
        if missing_display_category_book_ids
        else {}
    )
    results = []
    seen_titles: set[str] = set()
    for row in kindle_rows:
        topic_id = row.get("alert_topic_id")
        book_id = row["book_id"]
        display_category = str(row.get("display_category") or "").strip() or None
        results.append(
            {
                "book_id": book_id,
                "asin": row["asin"],
                "title": row["title"],
                "author": row["author"],
                "kindle_unlimited": row["kindle_unlimited"],
                "alert_id": row["alert_id"],
                "alert_status": row["alert_status"],
                "detected_date": row.get("detected_date"),
                "bsr_current": row.get("bsr_current"),
                "bsr_improvement": row.get("bsr_improvement"),
                "topic_id": topic_id,
                "watchlist_active": row.get("watchlist_active"),
                "source": "kindle",
                "total_views": None,
                "post_count": None,
                "category": display_category or tracking_categories.get(book_id),
            }
        )
        seen_titles.add(row["title"].lower())

    remaining = limit - len(results)
    if remaining > 0:
        tiktok_rows = _safe_query(
            """
            SELECT book_title, book_author, post_count, total_views, topic_id
            FROM tiktok_book_mention
            WHERE book_title ILIKE %s ESCAPE '\\'
               OR book_author ILIKE %s ESCAPE '\\'
            ORDER BY total_views DESC
            LIMIT %s
            """,
            [term, term, remaining],
        )
        tt_topic_ids = [
            row["topic_id"] for row in tiktok_rows if row.get("topic_id") is not None
        ]
        watchlist_lookup: dict[int, bool] = {}
        if tt_topic_ids:
            tw_rows = _safe_query(
                "SELECT topic_id, is_active FROM topic_watchlist WHERE topic_id = ANY(%s)",
                [tt_topic_ids],
            )
            watchlist_lookup = {row["topic_id"]: row["is_active"] for row in tw_rows}

        for row in tiktok_rows:
            if row["book_title"].lower() in seen_titles:
                continue
            tt_topic = row.get("topic_id")
            tw_active = watchlist_lookup.get(tt_topic) if tt_topic else None
            results.append(
                {
                    "book_id": None,
                    "asin": None,
                    "title": row["book_title"],
                    "author": row.get("book_author"),
                    "kindle_unlimited": None,
                    "alert_id": None,
                    "alert_status": None,
                    "detected_date": None,
                    "bsr_current": None,
                    "bsr_improvement": None,
                    "topic_id": tt_topic,
                    "watchlist_active": tw_active,
                    "source": "tiktok",
                    "total_views": row.get("total_views"),
                    "post_count": row.get("post_count"),
                    "category": None,
                }
            )

    return {"items": results}


@router.get("/api/kindle/search-keepa")
def kindle_search_keepa(
    q: str = Query(..., min_length=2),
    limit: int = Query(10, ge=1, le=50),
):
    return search_keepa_books(q, limit=limit)
