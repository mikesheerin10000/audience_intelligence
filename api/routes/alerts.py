from __future__ import annotations

import json
import logging
from datetime import date

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from api.helpers import PYTHON, _safe_query, _safe_transaction, _safe_write
from api.jobs import start_job
from api.services.kindle_books import (
    _build_book_summary,
    _merge_corroboration,
    _set_cached_corroboration,
    apply_kindle_alert_categories,
)
from db.app_config import get_kindle_keepa_last_success_date
from engine.corroboration import build_display_ai_digest
from engine.promoter import (
    backfill_tiktok_book_signals,
    backfill_tiktok_signals,
    build_promote_writes,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def _to_iso_date_str(value) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    text = str(value)
    return text[:10] if text else None


def _normalize_category_names(value) -> list[str]:
    raw_values = value if isinstance(value, list) else [value]
    names: list[str] = []
    seen: set[str] = set()
    for raw in raw_values:
        if not isinstance(raw, str):
            continue
        name = raw.strip()
        if not name or name in seen:
            continue
        names.append(name)
        seen.add(name)
    return names


def _refresh_kindle_alert_corroboration(
    asin: str,
    title: str,
    author: str | None,
    include_instagram: bool = False,
) -> dict[str, object]:
    from engine.corroboration import corroborate_spike

    payload = corroborate_spike(
        asin,
        title,
        author,
        include_instagram=include_instagram,
    )
    return payload if isinstance(payload, dict) else {}


def _refresh_kindle_alert_instagram(
    asin: str,
    title: str,
    author: str | None,
    existing_instagram: dict[str, object] | None = None,
    force: bool = False,
) -> dict[str, object]:
    from engine.bsr_detector import corroborate_instagram_for_book

    payload = corroborate_instagram_for_book(
        asin,
        title,
        author,
        force=force,
        existing_instagram=existing_instagram,
    )
    return payload if isinstance(payload, dict) else {}


def _build_alert_origin_payload(row):
    from engine.triage import _build_origin_payload

    return _build_origin_payload(row)


def _triage_alert_with_persisted_corroboration(
    alert_id: int,
    corroboration: dict[str, object],
    spike_source: str,
    origin: dict[str, object] | None,
):
    from engine.triage import triage_alert

    return triage_alert(
        alert_id,
        corroboration,
        spike_source,
        origin=origin,
        persist_corroboration=corroboration,
    )


def _normalize_alert_payload(value) -> dict[str, object]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _detected_date_ordinal(value: object) -> int:
    if isinstance(value, date):
        return value.toordinal()
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10]).toordinal()
        except ValueError:
            return date.min.toordinal()
    return date.min.toordinal()


def _category_sort_key(row: dict[str, object]) -> tuple[int, str, str, int, int]:
    category = str(row.get("category") or "").strip().lower()
    title = str(row.get("subject_title") or "").strip().lower()
    detected = _detected_date_ordinal(row.get("detected_date"))
    try:
        row_id = int(row.get("id") or 0)
    except (TypeError, ValueError):
        row_id = 0
    return (0 if category else 1, category, title, -detected, -row_id)


def _attach_display_ai_digest(row: dict[str, object]) -> dict[str, object]:
    normalized = dict(row)
    normalized["ai_digest"] = build_display_ai_digest(
        str(normalized.get("subject_title") or ""),
        str(normalized.get("subject_author") or ""),
        _normalize_alert_payload(normalized.get("corroboration")),
    )
    return normalized


def _load_refreshable_kindle_alert(alert_id: int):
    rows = _safe_query(
        "SELECT * FROM discovery_alert WHERE id = %s",
        [alert_id],
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Alert not found")

    alert = rows[0]
    if alert.get("source") != "kindle":
        raise HTTPException(
            status_code=400,
            detail="Corroboration refresh is only supported for Kindle alerts",
        )

    source_ref = _normalize_alert_payload(alert.get("source_ref"))
    asin = str(source_ref.get("asin") or "").strip()
    title = str(alert.get("subject_title") or "").strip()
    author = str(alert.get("subject_author") or "").strip()
    if not asin or not title:
        raise HTTPException(
            status_code=400,
            detail="Kindle alert is missing ASIN or title for corroboration refresh",
        )
    return alert, asin, title, author


def _persist_refreshed_kindle_alert(
    alert_id: int,
    alert: dict[str, object],
    asin: str,
    corroboration: dict[str, object],
):
    from engine.triage import _merge_corroboration as _merge_full_corroboration

    current_corroboration = _normalize_alert_payload(alert.get("corroboration"))
    merged_corroboration = _merge_full_corroboration(
        current_corroboration,
        corroboration,
    )
    origin = _build_alert_origin_payload(alert)
    _triage_alert_with_persisted_corroboration(
        alert_id,
        merged_corroboration,
        str(alert.get("source") or ""),
        origin,
    )
    _set_cached_corroboration(asin, merged_corroboration)

    refreshed_rows = _safe_query(
        "SELECT * FROM discovery_alert WHERE id = %s",
        [alert_id],
    )
    if not refreshed_rows:
        raise HTTPException(status_code=404, detail="Alert not found after refresh")
    refreshed = dict(refreshed_rows[0])
    refreshed["source_ref"] = _normalize_alert_payload(refreshed.get("source_ref"))
    refreshed["corroboration"] = _normalize_alert_payload(
        refreshed.get("corroboration")
    )
    return _attach_display_ai_digest(refreshed)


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
    category_name: list[str] | None = Query(None),
    min_improvement: float = Query(None),
    max_bsr: int = Query(None),
    tracked_only: bool = Query(False),
    kindle_unlimited: bool = Query(None),
    triage_status: str = Query(None),
):
    source = source if isinstance(source, str) and source.strip() else None
    status = status if isinstance(status, str) and status.strip() else "new"
    subject_type = (
        subject_type if isinstance(subject_type, str) and subject_type.strip() else None
    )
    sort = sort if isinstance(sort, str) and sort.strip() else "newest"
    spike_type = (
        spike_type if isinstance(spike_type, str) and spike_type.strip() else None
    )
    triage_status = (
        triage_status
        if isinstance(triage_status, str) and triage_status.strip()
        else None
    )
    category_id = category_id if isinstance(category_id, int) else None
    max_age_days = max_age_days if isinstance(max_age_days, int) else None
    min_improvement = (
        min_improvement
        if isinstance(min_improvement, (int, float))
        and not isinstance(min_improvement, bool)
        else None
    )
    max_bsr = max_bsr if isinstance(max_bsr, int) else None
    tracked_only = tracked_only if isinstance(tracked_only, bool) else False
    kindle_unlimited = kindle_unlimited if isinstance(kindle_unlimited, bool) else None
    limit = limit if isinstance(limit, int) else 500
    offset = offset if isinstance(offset, int) else 0
    normalized_category_names = _normalize_category_names(category_name)
    use_python_kindle_category_ops = source == "kindle" and (
        sort == "category" or bool(normalized_category_names)
    )
    clauses = ["status = %s"]
    params: list = [status]
    if status == "dismissed":
        clauses.append(
            "NOT EXISTS (SELECT 1 FROM topic_watchlist tw WHERE tw.topic_id = discovery_alert.topic_id AND tw.is_active = TRUE)"
        )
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
    if normalized_category_names and not use_python_kindle_category_ops:
        clauses.append(
            """
            (
                COALESCE(
                    NULLIF(details->>'category_name', ''),
                    details->>'tracking_category'
                ) = ANY(%s)
                OR EXISTS (
                    SELECT 1
                    FROM kindle_category kc
                    WHERE kc.id::text = discovery_alert.source_ref->>'category_id'
                      AND kc.category_name = ANY(%s)
                      AND kc.tracked = TRUE
                )
            )
            """
        )
        params.extend([normalized_category_names, normalized_category_names])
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
        "category": "subject_title ASC" + tiebreak,
    }
    order = sort_map.get(sort, "detected_date DESC, id DESC")
    where = " AND ".join(clauses)

    if use_python_kindle_category_ops:
        rows = _safe_query(
            f"""
            SELECT *
            FROM discovery_alert
            WHERE {where}
            ORDER BY {order}
            """,
            params[:],
        )
        items = [
            _attach_display_ai_digest(item)
            for item in apply_kindle_alert_categories([dict(row) for row in rows])
        ]
        if normalized_category_names:
            selected_category_names = set(normalized_category_names)
            items = [
                item
                for item in items
                if str(item.get("category") or "").strip() in selected_category_names
            ]
        if sort == "category":
            items = sorted(items, key=_category_sort_key)
        total = len(items)
        return {"items": items[offset : offset + limit], "total": total}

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
    return {
        "items": [
            _attach_display_ai_digest(item)
            for item in apply_kindle_alert_categories([dict(row) for row in rows])
        ],
        "total": total,
    }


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
    return _attach_display_ai_digest(dict(rows[0]))


@router.post("/api/alerts/{alert_id}/refresh-corroboration")
def refresh_alert_corroboration(alert_id: int):
    alert, asin, title, author = _load_refreshable_kindle_alert(alert_id)
    corroboration = _refresh_kindle_alert_corroboration(
        asin,
        title,
        author,
        include_instagram=False,
    )
    return _persist_refreshed_kindle_alert(alert_id, alert, asin, corroboration)


@router.post("/api/alerts/{alert_id}/refresh-instagram")
def refresh_alert_instagram(alert_id: int):
    alert, asin, title, author = _load_refreshable_kindle_alert(alert_id)
    current_corroboration = _normalize_alert_payload(alert.get("corroboration"))
    existing_instagram = (
        current_corroboration.get("instagram")
        if isinstance(current_corroboration.get("instagram"), dict)
        else None
    )
    instagram = _refresh_kindle_alert_instagram(
        asin,
        title,
        author,
        existing_instagram=existing_instagram,
        force=False,
    )
    merged = _merge_corroboration(current_corroboration, instagram)
    return _persist_refreshed_kindle_alert(alert_id, alert, asin, merged)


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
            (
                """
                UPDATE discovery_alert
                SET status = 'archived', updated_at = NOW()
                WHERE topic_id = %s AND id != %s AND status = 'dismissed'
                """,
                [topic_id, alert_id],
            ),
        ]
        _safe_transaction(writes)
    else:
        _safe_write(
            "UPDATE discovery_alert SET status = %s, updated_at = NOW() WHERE id = %s",
            [payload.status, alert_id],
        )
    return {"ok": True}


class PromoteRequest(BaseModel):
    auto_setup: bool = False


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

    writes = build_promote_writes(
        topic_id, alert_id, source, ref, alert, category=category
    )
    _safe_transaction(writes)

    # Backfill TikTok signals outside the transaction (non-critical, best-effort)
    if source == "tiktok_group" and ref.get("group_id"):
        backfill_tiktok_signals(topic_id, [ref["group_id"]])
    elif source == "tiktok_book" and ref.get("group_ids"):
        backfill_tiktok_book_signals(
            topic_id,
            ref.get("book_title") or alert.get("subject_title") or "",
            ref["group_ids"],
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
