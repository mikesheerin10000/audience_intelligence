from __future__ import annotations

import json
import logging

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from api.helpers import PYTHON, _safe_query, _safe_transaction, _safe_write
from api.jobs import start_job
from api.services.kindle_books import _build_book_summary
from db.app_config import get_kindle_keepa_last_success_date

logger = logging.getLogger(__name__)

router = APIRouter()


def _to_iso_date_str(value) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    text = str(value)
    return text[:10] if text else None


@router.get("/api/alerts")
def list_alerts(
    source: str = Query(None),
    status: str = Query("new"),
    subject_type: str = Query(None),
    max_age_days: int = Query(None),
    sort: str = Query("newest"),
    limit: int = Query(500, ge=1, le=500),
    offset: int = Query(0, ge=0),
    spike_type: str = Query(None),
    category_id: int = Query(None),
    min_improvement: float = Query(None),
    max_bsr: int = Query(None),
    tracked_only: bool = Query(False),
    kindle_unlimited: bool = Query(None),
    triage_status: str = Query(None),
):
    clauses = ["status = %s"]
    params: list = [status]
    if source:
        if source == "tiktok":
            clauses.append("source IN ('tiktok_group', 'tiktok_book')")
        elif source == "instagram":
            clauses.append("source = 'instagram_group'")
        else:
            clauses.append("source = %s")
            params.append(source)
    if subject_type:
        clauses.append("subject_type = %s")
        params.append(subject_type)
    if max_age_days is not None:
        clauses.append("detected_date >= CURRENT_DATE - %s * interval '1 day'")
        params.append(max_age_days)
    if spike_type:
        clauses.append("details->>'spike_type' = %s")
        params.append(spike_type)
    if category_id is not None:
        clauses.append("source_ref->>'category_id' = %s")
        params.append(str(category_id))
    if min_improvement is not None:
        clauses.append("improvement >= %s")
        params.append(min_improvement)
    if max_bsr is not None:
        clauses.append("current_value <= %s")
        params.append(max_bsr)
    if tracked_only:
        clauses.append(
            "EXISTS (SELECT 1 FROM topic_watchlist tw WHERE tw.topic_id = discovery_alert.topic_id AND tw.is_active = TRUE)"
        )
    if kindle_unlimited is not None:
        clauses.append(
            """
            EXISTS (
                SELECT 1
                FROM kindle_book kb
                WHERE kb.asin = discovery_alert.source_ref->>'asin'
                  AND kb.kindle_unlimited = %s
            )
            """
        )
        params.append(kindle_unlimited)
    if triage_status:
        clauses.append("triage_status = %s")
        params.append(triage_status)

    tiebreak = ", detected_date DESC, id DESC"
    sort_map = {
        "biggest": "improvement DESC" + tiebreak,
        "oldest": "detected_date ASC, id ASC",
        "best_bsr": "current_value ASC NULLS LAST" + tiebreak,
        "title": "subject_title ASC" + tiebreak,
        "best_corroboration": "corroboration_score DESC NULLS LAST" + tiebreak,
    }
    order = sort_map.get(sort, "detected_date DESC, id DESC")
    where = " AND ".join(clauses)

    count_rows = _safe_query(
        f"SELECT COUNT(*) as total FROM discovery_alert WHERE {where}",
        params[:],
    )
    total = count_rows[0]["total"] if count_rows else 0

    params.append(limit)
    params.append(offset)

    rows = _safe_query(
        f"""
        SELECT *
        FROM discovery_alert
        WHERE {where}
        ORDER BY {order}
        LIMIT %s OFFSET %s
        """,
        params,
    )
    return {"items": rows, "total": total}


@router.get("/api/alerts/counts")
def alert_counts(
    source: str = Query(None),
    max_age_days: int = Query(None),
):
    clauses: list[str] = []
    params: list = []
    if source:
        clauses.append("source = %s")
        params.append(source)
    if max_age_days is not None:
        clauses.append("detected_date >= CURRENT_DATE - %s * interval '1 day'")
        params.append(max_age_days)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = _safe_query(
        f"""
        SELECT status, COUNT(*) as count
        FROM discovery_alert
        {where}
        GROUP BY status
        """,
        params or None,
    )
    if source == "kindle":
        # "Last scan" for Kindle should reflect raw Keepa ingest freshness,
        # not whether spike alerts were generated.
        last_row = _safe_query(
            """
            SELECT kr.snapshot_date AS last_scan
            FROM kindle_ranking kr
            JOIN kindle_category kc ON kc.id = kr.category_id
            WHERE kc.tracked = TRUE
            ORDER BY kr.snapshot_date DESC
            LIMIT 1
            """
        )
        ranking_last_scan = (
            _to_iso_date_str(last_row[0]["last_scan"]) if last_row else None
        )
        checkpoint_last_scan = get_kindle_keepa_last_success_date()
        # ISO date strings sort lexicographically, so max(...) gives newest date.
        last_scan = max(
            [d for d in (ranking_last_scan, checkpoint_last_scan) if d],
            default=None,
        )
    else:
        last_row = _safe_query(
            f"SELECT MAX(detected_date) as last_scan FROM discovery_alert {where}",
            params or None,
        )
        last_scan = _to_iso_date_str(last_row[0]["last_scan"]) if last_row else None
    result = {r["status"]: r["count"] for r in rows}
    result["_last_scan_date"] = last_scan
    return result


@router.get("/api/alerts/triage-summary")
def triage_summary(
    max_age_days: int = Query(7),
    source: str = Query(None),
    status: str = Query(None),
):
    clauses = ["detected_date >= CURRENT_DATE - %s * interval '1 day'"]
    params: list = [max_age_days]
    if source:
        clauses.append("source = %s")
        params.append(source)
    if status:
        clauses.append("status = %s")
        params.append(status)
    where = " AND ".join(clauses)
    rows = _safe_query(
        f"""
        SELECT COALESCE(triage_status, 'pending') AS triage_status,
               COUNT(*) AS count,
               ROUND(AVG(corroboration_score)::numeric, 1) AS avg_score
        FROM discovery_alert
        WHERE {where}
        GROUP BY COALESCE(triage_status, 'pending')
        ORDER BY count DESC
        """,
        params,
    )
    return {
        r["triage_status"]: {"count": r["count"], "avg_score": r["avg_score"]}
        for r in rows
    }


@router.get("/api/alerts/{alert_id}")
def get_alert(alert_id: int):
    rows = _safe_query(
        "SELECT * FROM discovery_alert WHERE id = %s",
        [alert_id],
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Alert not found")
    return rows[0]


VALID_ALERT_STATUSES = {"new", "promoted", "dismissed", "archived"}


class AlertStatusUpdate(BaseModel):
    status: str


@router.post("/api/alerts/{alert_id}/status")
def update_alert_status(alert_id: int, payload: AlertStatusUpdate):
    if payload.status not in VALID_ALERT_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status. Must be one of: {', '.join(sorted(VALID_ALERT_STATUSES))}",
        )
    check = _safe_query(
        "SELECT id, topic_id FROM discovery_alert WHERE id = %s", [alert_id]
    )
    if not check:
        raise HTTPException(status_code=404, detail="Alert not found")
    if payload.status == "dismissed":
        topic_id = check[0].get("topic_id")
        writes: list[tuple[str, list | None]] = [
            (
                "UPDATE discovery_alert SET status = %s, updated_at = NOW() WHERE id = %s",
                [payload.status, alert_id],
            ),
        ]
        if topic_id:
            writes.append(
                (
                    "UPDATE topic_watchlist SET is_active = FALSE WHERE topic_id = %s",
                    [topic_id],
                )
            )
            writes.append(
                (
                    """
                UPDATE discovery_alert
                SET status = 'dismissed', updated_at = NOW()
                WHERE topic_id = %s AND id != %s AND status = 'new'
                """,
                    [topic_id, alert_id],
                )
            )
        _safe_transaction(writes)
    elif payload.status == "new" and check[0].get("topic_id"):
        topic_id = check[0]["topic_id"]
        writes = [
            (
                "UPDATE discovery_alert SET status = 'promoted', updated_at = NOW() WHERE id = %s",
                [alert_id],
            ),
            (
                "UPDATE topic_watchlist SET is_active = TRUE WHERE topic_id = %s",
                [topic_id],
            ),
        ]
        _safe_transaction(writes)
    else:
        _safe_write(
            "UPDATE discovery_alert SET status = %s, updated_at = NOW() WHERE id = %s",
            [payload.status, alert_id],
        )
    return {"ok": True}


def _backfill_tiktok_signals(topic_id: int, group_ids: list):
    if not group_ids:
        return
    try:
        placeholders = ", ".join(["%s"] * len(group_ids))
        rows = _safe_query(
            f"""
            SELECT snapshot_date,
                   SUM(post_count) as post_count,
                   AVG(avg_views)::real as avg_views,
                   SUM(unique_creators) as unique_creators
            FROM tiktok_hashtag_daily
            WHERE group_id IN ({placeholders})
            GROUP BY snapshot_date
            ORDER BY snapshot_date ASC
            """,
            group_ids,
        )
        for row in rows:
            for metric, col in [
                ("posts_per_day", "post_count"),
                ("avg_views", "avg_views"),
                ("unique_creators", "unique_creators"),
            ]:
                val = row.get(col)
                if val is None:
                    continue
                _safe_write(
                    """
                    INSERT INTO signal_snapshot (topic_id, source, metric_name, snapshot_date, metric_value)
                    VALUES (%s, 'tiktok', %s, %s, %s)
                    ON CONFLICT DO NOTHING
                    """,
                    [topic_id, metric, row["snapshot_date"], float(val)],
                )
    except Exception:
        logger.warning(
            "Failed to backfill TikTok signals for topic %s", topic_id, exc_info=True
        )


class PromoteRequest(BaseModel):
    auto_setup: bool = False


def _load_topic_config(topic_id: int) -> dict:
    existing = _safe_query("SELECT source_config FROM topic WHERE id = %s", [topic_id])
    if existing and existing[0].get("source_config"):
        raw = existing[0]["source_config"]
        return raw if isinstance(raw, dict) else json.loads(raw)
    return {}


def _build_promote_writes(
    topic_id: int,
    alert_id: int,
    source: str,
    ref: dict,
    alert: dict,
    category: str | None = None,
) -> list[tuple[str, list | None]]:
    writes: list[tuple[str, list | None]] = []

    if category:
        writes.append(
            (
                "UPDATE topic SET category = %s, updated_at = NOW() WHERE id = %s",
                [category, topic_id],
            )
        )

    if source == "kindle":
        asin = ref.get("asin")
        if asin:
            config = _load_topic_config(topic_id)
            keepa_cfg = config.get("keepa", {})
            existing_asins = keepa_cfg.get("asins", {})
            if isinstance(existing_asins, list):
                existing_asins = {a: "" for a in existing_asins}
            elif not isinstance(existing_asins, dict):
                existing_asins = {}
            existing_asins[asin] = alert["subject_title"]
            keepa_cfg["asins"] = existing_asins
            config["keepa"] = keepa_cfg
            writes.append(
                (
                    "UPDATE topic SET source_config = %s::jsonb, updated_at = NOW() WHERE id = %s",
                    [json.dumps(config), topic_id],
                )
            )

    elif source == "tiktok_group":
        group_id = ref.get("group_id")
        if group_id:
            writes.append(
                (
                    "UPDATE tiktok_hashtag_group SET topic_id = %s WHERE id = %s",
                    [topic_id, group_id],
                )
            )
            config = _load_topic_config(topic_id)
            tiktok_cfg = config.get("tiktok", {})
            group_ids = tiktok_cfg.get("group_ids", [])
            if group_id not in group_ids:
                group_ids.append(group_id)
            tiktok_cfg["group_ids"] = group_ids
            config["tiktok"] = tiktok_cfg
            writes.append(
                (
                    "UPDATE topic SET source_config = %s::jsonb, updated_at = NOW() WHERE id = %s",
                    [json.dumps(config), topic_id],
                )
            )

    elif source == "tiktok_book":
        group_ids = ref.get("group_ids", [])
        book_title = ref.get("book_title", alert["subject_title"])
        writes.append(
            (
                "UPDATE tiktok_book_mention SET topic_id = %s WHERE book_title = %s AND topic_id IS NULL",
                [topic_id, book_title],
            )
        )
        if group_ids:
            for gid in group_ids:
                writes.append(
                    (
                        "UPDATE tiktok_hashtag_group SET topic_id = %s WHERE id = %s AND topic_id IS NULL",
                        [topic_id, gid],
                    )
                )
            config = _load_topic_config(topic_id)
            tiktok_cfg = config.get("tiktok", {})
            current_ids = tiktok_cfg.get("group_ids", [])
            for gid in group_ids:
                if gid not in current_ids:
                    current_ids.append(gid)
            tiktok_cfg["group_ids"] = current_ids
            config["tiktok"] = tiktok_cfg
            writes.append(
                (
                    "UPDATE topic SET source_config = %s::jsonb, updated_at = NOW() WHERE id = %s",
                    [json.dumps(config), topic_id],
                )
            )

    elif source == "instagram_group":
        group_id = ref.get("group_id")
        if group_id:
            writes.append(
                (
                    "UPDATE instagram_hashtag_group SET topic_id = %s WHERE id = %s",
                    [topic_id, group_id],
                )
            )
            config = _load_topic_config(topic_id)
            ig_cfg = config.get("instagram", {})
            ig_group_ids = ig_cfg.get("group_ids", [])
            if group_id not in ig_group_ids:
                ig_group_ids.append(group_id)
            ig_cfg["group_ids"] = ig_group_ids
            config["instagram"] = ig_cfg
            writes.append(
                (
                    "UPDATE topic SET source_config = %s::jsonb, updated_at = NOW() WHERE id = %s",
                    [json.dumps(config), topic_id],
                )
            )

    writes.append(
        (
            """
        INSERT INTO topic_watchlist (topic_id, is_active, added_at)
        VALUES (%s, TRUE, NOW())
        ON CONFLICT (topic_id) DO UPDATE SET is_active = TRUE
        """,
            [topic_id],
        )
    )
    writes.append(
        (
            "UPDATE discovery_alert SET status = 'promoted', topic_id = %s, updated_at = NOW() WHERE id = %s",
            [topic_id, alert_id],
        )
    )
    return writes


@router.post("/api/alerts/{alert_id}/promote")
def promote_alert(alert_id: int, payload: PromoteRequest):
    from engine.topic_resolver import create_topic as create_topic_impl

    rows = _safe_query(
        "SELECT * FROM discovery_alert WHERE id = %s",
        [alert_id],
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Alert not found")
    alert = rows[0]

    source = alert["source"]
    ref = (
        alert["source_ref"]
        if isinstance(alert["source_ref"], dict)
        else json.loads(alert["source_ref"])
    )

    category = None
    if alert["subject_type"] == "book":
        category = "Books"
        if source == "kindle":
            asin = ref.get("asin")
            if isinstance(asin, str) and asin.strip():
                summary = _build_book_summary(asin.strip())
                if isinstance(summary, dict):
                    tracking_category = summary.get("tracking_category")
                    if isinstance(tracking_category, str) and tracking_category.strip():
                        category = tracking_category.strip()
    topic_id = create_topic_impl(alert["subject_title"], category=category)

    writes = _build_promote_writes(
        topic_id, alert_id, source, ref, alert, category=category
    )
    _safe_transaction(writes)

    # Backfill TikTok signals outside the transaction (non-critical, best-effort)
    if source == "tiktok_group" and ref.get("group_id"):
        _backfill_tiktok_signals(topic_id, [ref["group_id"]])
    elif source == "tiktok_book" and ref.get("group_ids"):
        _backfill_tiktok_signals(topic_id, ref["group_ids"])

    job_id = None
    if payload.auto_setup:
        commands = [
            [PYTHON, "-m", "scripts.resolve_sources", str(topic_id)],
            [PYTHON, "-m", "scripts.investigate", str(topic_id)],
        ]
        job = start_job(commands, label=f"Auto-setup topic {topic_id}")
        job_id = job.id

    return {"topic_id": topic_id, "job_id": job_id}
