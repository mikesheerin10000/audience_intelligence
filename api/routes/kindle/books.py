from __future__ import annotations

from fastapi import HTTPException, Query
from pydantic import BaseModel, Field

from api.helpers import _safe_query, _safe_write
from api.services.kindle_books import (
    _build_book_summary,
    _merge_corroboration,
    _persist_instagram_corroboration,
    _set_cached_corroboration,
)
from api.services.kindle_categories import (
    _book_categories_with_timeline,
    _invalidate_kindle_categories_cache,
    _keepa_json,
    _normalize_book_categories,
    _tracking_category_from_normalized,
)

from .router import router


@router.get("/api/kindle/book/{asin}/summary")
def kindle_book_summary(asin: str):
    result = _build_book_summary(asin)
    if result is None:
        raise HTTPException(status_code=404, detail="Book not found")
    return result


class BookNoteUpdateRequest(BaseModel):
    note: str = Field(default="", max_length=10000)


@router.post("/api/kindle/book/{asin}/note")
def kindle_book_update_note(asin: str, payload: BookNoteUpdateRequest):
    normalized_note = payload.note if payload.note.strip() else None
    rows = _safe_write(
        """
        UPDATE kindle_book
        SET note = %s,
            note_updated_at = NOW()
        WHERE asin = %s
        RETURNING note, note_updated_at
        """,
        [normalized_note, asin],
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Book not found")
    row = rows[0]
    return {
        "note": row.get("note"),
        "note_updated_at": row.get("note_updated_at"),
    }


@router.post("/api/kindle/book/{asin}/instagram/refresh")
def kindle_book_refresh_instagram(asin: str, force: bool = Query(False)):
    summary = _build_book_summary(asin)
    if summary is None:
        raise HTTPException(status_code=404, detail="Book not found")

    from engine.bsr_detector import corroborate_instagram_for_book

    book = summary.get("book") if isinstance(summary.get("book"), dict) else {}
    current_corroboration = (
        summary.get("corroboration")
        if isinstance(summary.get("corroboration"), dict)
        else None
    )
    existing_instagram = (
        current_corroboration.get("instagram")
        if isinstance(current_corroboration, dict)
        and isinstance(current_corroboration.get("instagram"), dict)
        else None
    )
    instagram = corroborate_instagram_for_book(
        asin,
        str(book.get("title", "")),
        str(book.get("author", "")),
        force=force,
        existing_instagram=existing_instagram,
    )
    if not isinstance(instagram, dict):
        instagram = {}

    merged = _merge_corroboration(current_corroboration, instagram)
    _set_cached_corroboration(asin, merged)
    _persist_instagram_corroboration(
        asin,
        instagram,
        current_corroboration=current_corroboration,
    )
    summary["corroboration"] = merged

    return {
        "instagram": instagram,
        "corroboration": merged,
    }


@router.get("/api/kindle/book/{asin}/full")
def kindle_book_full(asin: str, refresh: bool = Query(False)):
    from config.settings import KEEPA_API_KEY

    if not KEEPA_API_KEY:
        raise HTTPException(status_code=503, detail="KEEPA_API_KEY not configured")

    if not refresh:
        summary = _build_book_summary(asin)
        if summary is not None:
            if summary.get("corroboration") is None:
                from engine.bsr_detector import corroborate_spike

                book = summary["book"]
                if isinstance(book, dict):
                    corr = corroborate_spike(
                        asin,
                        str(book.get("title", "")),
                        str(book.get("author", "")),
                        include_instagram=False,
                    )
                    if not isinstance(corr, dict):
                        corr = {}
                    _set_cached_corroboration(asin, corr)
                    summary["corroboration"] = corr
            return summary

    from scripts.scan_kindle_categories import (
        _get_or_create_category,
        extract_current_price,
        store_bsr_history,
        upsert_book,
    )

    keepa_data = _keepa_json(
        "product",
        {
            "key": KEEPA_API_KEY,
            "domain": 1,
            "asin": asin,
            "history": 1,
            "rating": 1,
        },
        timeout=60,
    )
    products = keepa_data.get("products", [])
    if not isinstance(products, list) or not products:
        raise HTTPException(status_code=404, detail="Product not found on Keepa")
    product = products[0]
    if not isinstance(product, dict):
        raise HTTPException(
            status_code=502, detail="Keepa returned invalid product data"
        )

    price = extract_current_price(product)
    book_id = upsert_book(product, price)
    if book_id is None:
        raise HTTPException(status_code=500, detail="Failed to upsert book")

    primary_cat_id = _get_or_create_category("133140", "Kindle Store")
    store_bsr_history(product, book_id, primary_cat_id)
    _invalidate_kindle_categories_cache()

    raw_categories = _book_categories_with_timeline(book_id)
    normalized_categories = _normalize_book_categories(raw_categories)
    tracking_category = _tracking_category_from_normalized(normalized_categories)

    book_rows = _safe_query(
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
        WHERE id = %s
        """,
        [book_id],
    )
    book = book_rows[0] if book_rows else {}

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
    if alert_rows:
        alert = {
            "id": alert_rows[0]["id"],
            "status": alert_rows[0]["status"],
            "topic_id": alert_rows[0]["topic_id"],
        }

    from engine.bsr_detector import corroborate_spike

    title = str(product.get("title", ""))
    author = str(product.get("author", ""))
    corroboration = corroborate_spike(
        asin,
        title,
        author,
        include_instagram=False,
    )
    if not isinstance(corroboration, dict):
        corroboration = {}
    _set_cached_corroboration(asin, corroboration)

    return {
        "book": book,
        "categories": normalized_categories["categories"],
        "raw_categories": normalized_categories["raw_categories"],
        "category_note": normalized_categories["category_note"],
        "tracking_category": tracking_category,
        "corroboration": corroboration,
        "alert": alert,
    }
