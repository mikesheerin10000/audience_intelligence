from __future__ import annotations

from datetime import datetime
from typing import Any

TRACKED_CORROBORATION_SOURCES = (
    "google_trends",
    "reddit",
    "wikipedia",
    "goodreads",
)


def _as_float(value: object) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int(value: object) -> int | None:
    number = _as_float(value)
    if number is None:
        return None
    return int(round(number))


def _as_iso_datetime(value: object) -> str | None:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _pick_metadata(rows: list[dict[str, Any]]) -> dict[str, Any]:
    for row in rows:
        metadata = row.get("metadata")
        if isinstance(metadata, dict):
            return metadata
    return {}


def _pick_metric(
    rows_by_metric: dict[str, dict[str, Any]],
    metric_name: str,
) -> float | None:
    row = rows_by_metric.get(metric_name)
    if not row:
        return None
    return _as_float(row.get("metric_value"))


def _pick_snapshot_date(rows: list[dict[str, Any]]) -> str | None:
    snapshot_dates = [
        str(row.get("snapshot_date")).strip()
        for row in rows
        if str(row.get("snapshot_date") or "").strip()
    ]
    return max(snapshot_dates) if snapshot_dates else None


def _build_google_trends(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    rows_by_metric = {str(row.get("metric_name") or ""): row for row in rows}
    recent_avg = _pick_metric(rows_by_metric, "interest_7d_avg")
    current_interest = _pick_metric(rows_by_metric, "interest_over_time")
    related_rising_count = _pick_metric(rows_by_metric, "related_rising_count")
    breakout_flag = _pick_metric(rows_by_metric, "breakout_flag")
    if not any(
        (value or 0) > 0
        for value in (recent_avg, current_interest, related_rising_count, breakout_flag)
    ):
        return None

    metadata = _pick_metadata(rows)
    payload: dict[str, Any] = {
        "source_api": "tracked_signal_snapshot",
        "snapshot_date": _pick_snapshot_date(rows),
    }
    if recent_avg is not None:
        payload["recent_avg"] = recent_avg
    if current_interest is not None:
        payload["current_interest"] = current_interest
    if related_rising_count is not None:
        payload["related_rising_count"] = int(round(related_rising_count))
    keyword = str(metadata.get("keyword") or "").strip()
    if keyword:
        payload["matched_query"] = keyword
    if breakout_flag and breakout_flag > 0:
        payload["breakout_flag"] = True
    return payload


def _build_reddit(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    rows_by_metric = {str(row.get("metric_name") or ""): row for row in rows}
    recent_posts = _pick_metric(rows_by_metric, "posts_per_day_avg")
    unique_subreddits = _as_int(_pick_metric(rows_by_metric, "community_count"))
    metadata = _pick_metadata(rows)
    subreddits = [
        str(item).strip()
        for item in (metadata.get("communities") or [])
        if str(item).strip()
    ]
    if (recent_posts or 0) <= 0 and (unique_subreddits or 0) <= 0 and not subreddits:
        return None

    payload: dict[str, Any] = {
        "source_api": "tracked_signal_snapshot",
        "snapshot_date": _pick_snapshot_date(rows),
    }
    if recent_posts is not None:
        payload["recent_posts"] = recent_posts
    if unique_subreddits is not None:
        payload["unique_subreddits"] = unique_subreddits
    elif subreddits:
        payload["unique_subreddits"] = len(subreddits)
    if subreddits:
        payload["subreddits"] = subreddits
    return payload


def _build_wikipedia(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    rows_by_metric = {str(row.get("metric_name") or ""): row for row in rows}
    avg_daily_views = _pick_metric(rows_by_metric, "page_views")
    top_hit = _pick_metric(rows_by_metric, "top_1000_flag")
    if (avg_daily_views or 0) <= 0 and (top_hit or 0) <= 0:
        return None

    metadata = _pick_metadata(rows)
    articles = metadata.get("articles") or []
    matched_page = None
    if isinstance(articles, list):
        for item in articles:
            matched_page = str(item or "").strip() or None
            if matched_page:
                break
    top_article = str(metadata.get("article") or "").strip() or None
    payload: dict[str, Any] = {
        "source_api": "tracked_signal_snapshot",
        "snapshot_date": _pick_snapshot_date(rows),
    }
    if avg_daily_views is not None:
        payload["avg_daily_views"] = avg_daily_views
    if top_hit and top_hit > 0:
        payload["top_1000_flag"] = True
    if top_article or matched_page:
        payload["matched_page"] = top_article or matched_page
    return payload


def _build_goodreads(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    rows_by_metric = {str(row.get("metric_name") or ""): row for row in rows}
    total_reviews = _as_int(_pick_metric(rows_by_metric, "total_reviews"))
    total_ratings = _as_int(_pick_metric(rows_by_metric, "total_ratings"))
    avg_rating = _pick_metric(rows_by_metric, "avg_rating")
    if (
        (total_reviews or 0) <= 0
        and (total_ratings or 0) <= 0
        and (avg_rating or 0) <= 0
    ):
        return None

    payload: dict[str, Any] = {
        "signal_strength": "supporting",
        "source_api": "tracked_signal_snapshot",
        "snapshot_date": _pick_snapshot_date(rows),
    }
    if total_reviews is not None:
        payload["total_reviews"] = total_reviews
    if total_ratings is not None:
        payload["total_ratings"] = total_ratings
    if avg_rating is not None:
        payload["avg_rating"] = avg_rating
    return payload


def build_current_topic_corroboration(
    rows: list[dict[str, Any]] | None,
) -> dict[str, object | None]:
    normalized_rows = [row for row in (rows or []) if isinstance(row, dict)]
    latest_captured_at = max(
        (
            row.get("captured_at")
            for row in normalized_rows
            if isinstance(row.get("captured_at"), datetime)
        ),
        default=None,
    )

    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in normalized_rows:
        source = str(row.get("source") or "").strip()
        if source in TRACKED_CORROBORATION_SOURCES:
            grouped.setdefault(source, []).append(row)

    current_corroboration: dict[str, Any] = {}
    for source, builder in (
        ("google_trends", _build_google_trends),
        ("reddit", _build_reddit),
        ("wikipedia", _build_wikipedia),
        ("goodreads", _build_goodreads),
    ):
        payload = builder(grouped.get(source, []))
        if payload:
            current_corroboration[source] = payload

    return {
        "current_corroboration": current_corroboration or None,
        "current_corroboration_updated_at": _as_iso_datetime(latest_captured_at),
    }
