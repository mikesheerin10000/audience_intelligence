from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from api.helpers import PYTHON, _safe_query, _safe_write, start_job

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
            SELECT a.id, a.status, a.detected_date, a.bsr_current, a.bsr_improvement, a.topic_id
            FROM kindle_bsr_alert a
            WHERE a.book_id = kb.id
            ORDER BY a.detected_date DESC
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


@router.get("/api/kindle/alerts")
def kindle_alerts(
    status: str = Query("new"),
    max_age_days: int = Query(None),
    sort: str = Query("detected_date_desc"),
):
    clauses = ["a.status = %s"]
    params: list = [status]
    if max_age_days is not None:
        clauses.append("a.detected_date >= CURRENT_DATE - %s * interval '1 day'")
        params.append(max_age_days)
    order = (
        "a.bsr_improvement DESC"
        if sort == "bsr_improvement_desc"
        else "a.detected_date DESC"
    )
    rows = _safe_query(
        f"""
        SELECT a.*, kb.title, kb.author, kb.kindle_unlimited,
               kc.category_name, kc.amazon_node_id
        FROM kindle_bsr_alert a
        JOIN kindle_book kb ON kb.id = a.book_id
        JOIN kindle_category kc ON kc.id = a.category_id
        WHERE {" AND ".join(clauses)}
        ORDER BY {order}
        """,
        params,
    )
    return {"items": rows}


@router.get("/api/kindle/alerts/counts")
def kindle_alert_counts(max_age_days: int = Query(None)):
    age_filter = ""
    params: list = []
    if max_age_days is not None:
        age_filter = "WHERE detected_date >= CURRENT_DATE - %s * interval '1 day'"
        params.append(max_age_days)
    rows = _safe_query(
        f"""
        SELECT status, COUNT(*) as count
        FROM kindle_bsr_alert
        {age_filter}
        GROUP BY status
        """,
        params or None,
    )
    last_scan_rows = _safe_query(
        "SELECT MAX(detected_date) as last_scan FROM kindle_bsr_alert"
    )
    result = {r["status"]: r["count"] for r in rows}
    result["_last_scan_date"] = (
        last_scan_rows[0]["last_scan"] if last_scan_rows else None
    )
    return result


class AlertStatusRequest(BaseModel):
    status: str


@router.post("/api/kindle/alerts/{alert_id}/status")
def kindle_alert_update(alert_id: int, payload: AlertStatusRequest):
    _safe_write(
        "UPDATE kindle_bsr_alert SET status = %s, updated_at = NOW() WHERE id = %s",
        [payload.status, alert_id],
    )
    return {"ok": True}


class TrackAlertRequest(BaseModel):
    auto_setup: bool = False


@router.post("/api/kindle/alerts/{alert_id}/track")
def kindle_alert_track(alert_id: int, payload: TrackAlertRequest):
    from engine.topic_resolver import create_topic as create_topic_impl

    rows = _safe_query(
        """
        SELECT a.*, kb.title, kb.author, kc.category_name
        FROM kindle_bsr_alert a
        JOIN kindle_book kb ON kb.id = a.book_id
        JOIN kindle_category kc ON kc.id = a.category_id
        WHERE a.id = %s
        """,
        [alert_id],
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Alert not found")
    alert = rows[0]

    topic_id = create_topic_impl(alert["title"], category="Books")
    asin_config = {alert["asin"]: alert["title"]}
    _safe_write(
        """
        UPDATE topic
        SET source_config = COALESCE(source_config, '{}'::jsonb)
            || jsonb_build_object('keepa', jsonb_build_object('asins', %s::jsonb))
        WHERE id = %s
        """,
        [json.dumps(asin_config), topic_id],
    )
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
        "UPDATE kindle_bsr_alert SET status = 'promoted', topic_id = %s, updated_at = NOW() WHERE id = %s",
        [topic_id, alert_id],
    )

    job_id = None
    if payload.auto_setup:
        commands = [
            [PYTHON, "-m", "scripts.resolve_sources", str(topic_id)],
            [PYTHON, "-m", "scripts.investigate", str(topic_id)],
        ]
        job = start_job(commands, label=f"Auto-setup topic {topic_id}")
        job_id = job.id

    return {"topic_id": topic_id, "job_id": job_id}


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
