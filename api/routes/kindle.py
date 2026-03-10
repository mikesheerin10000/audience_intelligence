from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from api.helpers import _safe_query, _safe_write

router = APIRouter()


@router.get("/api/kindle/search")
def kindle_search(
    q: str = Query("", min_length=1),
    limit: int = Query(20, ge=1, le=100),
):
    term = f"%{q}%"
    kindle_rows = _safe_query(
        """
        SELECT
            kb.id AS book_id,
            kb.asin,
            kb.title,
            kb.author,
            kb.kindle_unlimited,
            la.id AS alert_id,
            la.status AS alert_status,
            la.detected_date,
            la.bsr_current,
            la.bsr_improvement,
            la.topic_id AS alert_topic_id,
            tw.is_active AS watchlist_active
        FROM kindle_book kb
        LEFT JOIN LATERAL (
            SELECT da.id, da.status, da.detected_date,
                   da.current_value AS bsr_current,
                   da.improvement AS bsr_improvement,
                   da.topic_id
            FROM discovery_alert da
            WHERE da.source = 'kindle'
              AND da.source_ref->>'asin' = kb.asin
            ORDER BY da.detected_date DESC
            LIMIT 1
        ) la ON TRUE
        LEFT JOIN topic_watchlist tw
            ON tw.topic_id = la.topic_id AND la.topic_id IS NOT NULL
        WHERE kb.title ILIKE %s
           OR kb.author ILIKE %s
           OR kb.asin ILIKE %s
        ORDER BY la.detected_date DESC NULLS LAST, kb.title ASC
        LIMIT %s
        """,
        [term, term, term, limit],
    )

    results = []
    seen_titles: set[str] = set()
    for r in kindle_rows:
        topic_id = r.get("alert_topic_id")
        results.append(
            {
                "book_id": r["book_id"],
                "asin": r["asin"],
                "title": r["title"],
                "author": r["author"],
                "kindle_unlimited": r["kindle_unlimited"],
                "alert_id": r["alert_id"],
                "alert_status": r["alert_status"],
                "detected_date": r.get("detected_date"),
                "bsr_current": r.get("bsr_current"),
                "bsr_improvement": r.get("bsr_improvement"),
                "topic_id": topic_id,
                "watchlist_active": r.get("watchlist_active"),
                "source": "kindle",
                "total_views": None,
                "post_count": None,
            }
        )
        seen_titles.add(r["title"].lower())

    remaining = limit - len(results)
    if remaining > 0:
        tiktok_rows = _safe_query(
            """
            SELECT book_title, book_author, post_count, total_views, topic_id
            FROM tiktok_book_mention
            WHERE book_title ILIKE %s
               OR book_author ILIKE %s
            ORDER BY total_views DESC
            LIMIT %s
            """,
            [term, term, remaining],
        )
        for r in tiktok_rows:
            if r["book_title"].lower() in seen_titles:
                continue
            tt_topic = r.get("topic_id")
            tw_active = None
            if tt_topic:
                tw_rows = _safe_query(
                    "SELECT is_active FROM topic_watchlist WHERE topic_id = %s",
                    [tt_topic],
                )
                tw_active = tw_rows[0]["is_active"] if tw_rows else None
            results.append(
                {
                    "book_id": None,
                    "asin": None,
                    "title": r["book_title"],
                    "author": r.get("book_author"),
                    "kindle_unlimited": None,
                    "alert_id": None,
                    "alert_status": None,
                    "detected_date": None,
                    "bsr_current": None,
                    "bsr_improvement": None,
                    "topic_id": tt_topic,
                    "watchlist_active": tw_active,
                    "source": "tiktok",
                    "total_views": r.get("total_views"),
                    "post_count": r.get("post_count"),
                }
            )

    return {"items": results}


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
    rows = _safe_query(
        """
        SELECT DISTINCT ON (kc.category_name)
               kc.id, kc.amazon_node_id, kc.category_name, kc.parent_path, kc.category_path, kc.tracked
        FROM kindle_category kc
        LEFT JOIN kindle_ranking kr ON kr.category_id = kc.id
        WHERE kc.category_name NOT LIKE 'cat\\_%%'
        GROUP BY kc.id, kc.amazon_node_id, kc.category_name, kc.parent_path, kc.category_path, kc.tracked
        ORDER BY kc.category_name ASC, COUNT(kr.id) DESC
        """
    )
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


# --- Discoveries (GT/YT) ---


class DiscoveryTrackRequest(BaseModel):
    title: str


@router.post("/api/discoveries/google-trends/track")
def track_google_trends(payload: DiscoveryTrackRequest):
    from engine.topic_resolver import create_topic as create_topic_impl

    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Title required")
    topic_id = create_topic_impl(payload.title.strip())
    try:
        _safe_write(
            """
            INSERT INTO topic_watchlist (topic_id, is_active, added_at)
            VALUES (%s, TRUE, NOW())
            ON CONFLICT (topic_id) DO UPDATE
            SET is_active = TRUE
            """,
            [topic_id],
        )
    except Exception:
        pass
    _safe_write(
        "UPDATE google_trends_discovery SET topic_id = %s WHERE topic_title = %s AND topic_id IS NULL",
        [topic_id, payload.title],
    )
    return {"topic_id": topic_id}


@router.get("/api/kindle/search-keepa")
def kindle_search_keepa(
    q: str = Query(..., min_length=2),
    limit: int = Query(10, ge=1, le=50),
):
    import requests

    from config.settings import KEEPA_API_KEY

    if not KEEPA_API_KEY:
        raise HTTPException(status_code=503, detail="KEEPA_API_KEY not configured")

    search_resp = requests.get(
        "https://api.keepa.com/search",
        params={
            "key": KEEPA_API_KEY,
            "domain": 1,
            "type": "product",
            "term": q,
            "page": 0,
            "perPage": limit,
        },
        timeout=30,
    )
    search_resp.raise_for_status()
    asin_list = search_resp.json().get("asinList", [])
    if not asin_list:
        return {"items": []}

    prod_resp = requests.get(
        "https://api.keepa.com/product",
        params={
            "key": KEEPA_API_KEY,
            "domain": 1,
            "asin": ",".join(asin_list),
            "history": 0,
            "rating": 0,
        },
        timeout=30,
    )
    prod_resp.raise_for_status()
    products = prod_resp.json().get("products", [])

    items = []
    for p in products:
        images_csv = p.get("imagesCSV", "")
        image_url = None
        if images_csv:
            first_img = images_csv.split(",")[0]
            image_url = f"https://images-na.ssl-images-amazon.com/images/I/{first_img}"
        items.append(
            {
                "asin": p.get("asin"),
                "title": p.get("title"),
                "author": p.get("author"),
                "image_url": image_url,
            }
        )
    return {"items": items}


@router.get("/api/kindle/book/{asin}/full")
def kindle_book_full(asin: str):
    import requests

    from config.settings import KEEPA_API_KEY

    if not KEEPA_API_KEY:
        raise HTTPException(status_code=503, detail="KEEPA_API_KEY not configured")

    resp = requests.get(
        "https://api.keepa.com/product",
        params={
            "key": KEEPA_API_KEY,
            "domain": 1,
            "asin": asin,
            "history": 1,
            "rating": 1,
        },
        timeout=60,
    )
    resp.raise_for_status()
    products = resp.json().get("products", [])
    if not products:
        raise HTTPException(status_code=404, detail="Product not found on Keepa")

    product = products[0]

    from scripts.scan_kindle_categories import (
        _get_or_create_category,
        extract_current_price,
        store_bsr_history,
        upsert_book,
    )

    price = extract_current_price(product)
    book_id = upsert_book(product, price)
    if book_id is None:
        raise HTTPException(status_code=500, detail="Failed to upsert book")

    primary_cat_id = _get_or_create_category("133140", "Kindle Store")
    store_bsr_history(product, book_id, primary_cat_id)

    cat_rows = _safe_query(
        """
        SELECT DISTINCT kc.id AS category_id, kc.category_name
        FROM kindle_ranking kr
        JOIN kindle_category kc ON kc.id = kr.category_id
        WHERE kr.book_id = %s AND kr.bsr IS NOT NULL
        """,
        [book_id],
    )

    categories = []
    for cr in cat_rows:
        timeline_rows = _safe_query(
            """
            SELECT snapshot_date, bsr, price
            FROM kindle_ranking
            WHERE book_id = %s AND category_id = %s AND bsr IS NOT NULL
            ORDER BY snapshot_date ASC
            """,
            [book_id, cr["category_id"]],
        )
        categories.append(
            {
                "category_id": cr["category_id"],
                "category_name": cr["category_name"],
                "data_points": len(timeline_rows),
                "timeline": timeline_rows,
            }
        )

    from engine.bsr_detector import corroborate_spike

    title = product.get("title", "")
    author = product.get("author", "")
    corroboration = corroborate_spike(asin, title, author)

    alert_rows = _safe_query(
        """
        SELECT id, status, topic_id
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

    book_row = _safe_query(
        "SELECT id, asin, title, author, price, kindle_unlimited, star_rating, review_count FROM kindle_book WHERE id = %s",
        [book_id],
    )
    book = book_row[0] if book_row else {}

    return {
        "book": book,
        "categories": categories,
        "corroboration": corroboration,
        "alert": alert,
    }


@router.get("/api/kindle/book/{book_id}/all-categories")
def kindle_book_all_categories(book_id: int):
    rows = _safe_query(
        """
        SELECT DISTINCT kc.id AS category_id, kc.category_name
        FROM kindle_ranking kr
        JOIN kindle_category kc ON kc.id = kr.category_id
        WHERE kr.book_id = %s AND kr.bsr IS NOT NULL
        ORDER BY kc.category_name
        """,
        [book_id],
    )
    return {"items": rows}


@router.post("/api/discoveries/youtube/track")
def track_youtube(payload: DiscoveryTrackRequest):
    from engine.topic_resolver import create_topic as create_topic_impl

    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Title required")
    topic_id = create_topic_impl(payload.title.strip()[:120])
    try:
        _safe_write(
            """
            INSERT INTO topic_watchlist (topic_id, is_active, added_at)
            VALUES (%s, TRUE, NOW())
            ON CONFLICT (topic_id) DO UPDATE
            SET is_active = TRUE
            """,
            [topic_id],
        )
    except Exception:
        pass
    return {"topic_id": topic_id}
