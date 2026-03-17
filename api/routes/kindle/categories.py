from __future__ import annotations

from pydantic import BaseModel, Field

from api.helpers import _safe_query, _safe_write
from api.services.kindle_categories import (
    _book_categories_with_timeline,
    _get_cached_kindle_categories,
    _invalidate_kindle_categories_cache,
    _normalize_book_categories,
    _set_cached_kindle_categories,
)

from .router import router


@router.get("/api/kindle/bsr-timeline")
def kindle_bsr_timeline(book_id: int, category_id: int):
    rows = _safe_query(
        """
        SELECT snapshot_date, bsr, price, rank_position
        FROM kindle_ranking
        WHERE book_id = %s AND category_id = %s AND bsr IS NOT NULL
        ORDER BY snapshot_date ASC
        """,
        (book_id, category_id),
    )
    return {"items": rows}


@router.get("/api/kindle/categories")
def kindle_categories():
    cached = _get_cached_kindle_categories()
    if cached is not None:
        return {"items": cached}

    rows = _safe_query(
        """
        WITH rank_counts AS (
            SELECT category_id, COUNT(*) AS row_count
            FROM kindle_ranking
            GROUP BY category_id
        ),
        ranked AS (
            SELECT
                kc.id,
                kc.amazon_node_id,
                kc.category_name,
                kc.parent_path,
                kc.category_path,
                kc.tracked,
                ROW_NUMBER() OVER (
                    PARTITION BY kc.category_name
                    ORDER BY COALESCE(rc.row_count, 0) DESC, kc.id DESC
                ) AS rn
            FROM kindle_category kc
            LEFT JOIN rank_counts rc ON rc.category_id = kc.id
            WHERE kc.category_name NOT LIKE %s ESCAPE '\\'
        )
        SELECT id, amazon_node_id, category_name, parent_path, category_path, tracked
        FROM ranked
        WHERE rn = 1
        ORDER BY category_name ASC
        """,
        [r"cat\_%"],
    )
    _set_cached_kindle_categories(rows)
    return {"items": rows}


@router.get("/api/kindle/categories/tracked")
def kindle_categories_tracked():
    rows = _safe_query(
        """
        SELECT id, category_name, amazon_node_id
        FROM kindle_category
        WHERE tracked = TRUE
        ORDER BY category_name
        """
    )
    return {"items": rows}


class SetTrackedRequest(BaseModel):
    track_ids: list[int] = Field(default_factory=list)
    untrack_ids: list[int] = Field(default_factory=list)


@router.post("/api/kindle/categories/set-tracked")
def kindle_set_tracked(payload: SetTrackedRequest):
    if payload.track_ids:
        _safe_write(
            "UPDATE kindle_category SET tracked = TRUE WHERE id = ANY(%s)",
            [payload.track_ids],
        )
    if payload.untrack_ids:
        _safe_write(
            "UPDATE kindle_category SET tracked = FALSE WHERE id = ANY(%s)",
            [payload.untrack_ids],
        )
    _invalidate_kindle_categories_cache()
    return {"ok": True}


@router.get("/api/kindle/categories/history")
def kindle_category_history():
    rows = _safe_query(
        """
        SELECT kc.id, kc.category_name, kc.amazon_node_id,
               COUNT(DISTINCT kr.snapshot_date) as days_with_data
        FROM kindle_category kc
        LEFT JOIN kindle_ranking kr ON kr.category_id = kc.id
        WHERE kc.tracked = TRUE
        GROUP BY kc.id, kc.category_name, kc.amazon_node_id
        ORDER BY kc.category_name
        """
    )
    return {"items": rows}


@router.get("/api/kindle/categories/stats")
def kindle_category_stats():
    rows = _safe_query(
        """
        SELECT kc.id, kc.category_name, kc.amazon_node_id, kc.tracked,
               COUNT(DISTINCT kr.book_id) as books_tracked,
               COUNT(DISTINCT CASE WHEN kr.snapshot_date >= CURRENT_DATE - INTERVAL '7 days'
                     THEN kr.book_id END) as books_recent,
               COUNT(DISTINCT kr.snapshot_date) as days_with_data,
               MIN(kr.snapshot_date) as first_scan,
               MAX(kr.snapshot_date) as last_scan
        FROM kindle_category kc
        LEFT JOIN kindle_ranking kr ON kr.category_id = kc.id
        GROUP BY kc.id, kc.category_name, kc.amazon_node_id
        ORDER BY kc.tracked DESC, kc.category_name
        """
    )
    return {"items": rows}


@router.get("/api/kindle/book/{book_id}/all-categories")
def kindle_book_all_categories(book_id: int):
    raw = _book_categories_with_timeline(book_id)
    normalized = _normalize_book_categories(raw)
    return {
        "items": normalized["categories"],
        "raw_items": normalized["raw_categories"],
        "category_note": normalized["category_note"],
    }
