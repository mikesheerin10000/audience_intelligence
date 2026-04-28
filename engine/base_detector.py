import json
import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from db.connection import execute_query, execute_write

logger = logging.getLogger(__name__)

KINDLE_ALERT_COOLDOWN_DAYS = 7
TIKTOK_BOOK_ALERT_COOLDOWN_DAYS = 7
_SUPPRESSED_ALERT_STATUSES = {"dismissed", "archived"}
_ALERT_COOLDOWN_DAYS_BY_SOURCE = {
    "kindle": KINDLE_ALERT_COOLDOWN_DAYS,
    "tiktok_book": TIKTOK_BOOK_ALERT_COOLDOWN_DAYS,
}
_ALERT_SOURCE_LABELS = {
    "kindle": "Kindle",
    "tiktok_book": "TikTok book",
}


def _mean(values):
    if not values:
        return 0.0
    return sum(values) / len(values)


@dataclass
class DetectedAlert:
    source: str
    alert_type: str
    subject_type: str
    subject_title: str
    subject_author: Optional[str] = None
    source_ref: dict = field(default_factory=dict)
    spike_metric: Optional[str] = None
    current_value: Optional[float] = None
    avg_7d: Optional[float] = None
    avg_30d: Optional[float] = None
    improvement: Optional[float] = None
    details: dict = field(default_factory=dict)
    corroboration: dict = field(default_factory=dict)
    detected_date: date = field(default_factory=date.today)
    status: str = "new"


def _alert_origin_payload(alert: DetectedAlert) -> dict[str, object]:
    return {
        "spike_metric": alert.spike_metric,
        "current_value": alert.current_value,
        "avg_7d": alert.avg_7d,
        "avg_30d": alert.avg_30d,
        "improvement": alert.improvement,
        "details": alert.details,
    }


def _normalized_alert_text(value: object) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _alert_dedupe_label(alert: DetectedAlert) -> str:
    if alert.source == "kindle":
        return f"asin={alert.source_ref.get('asin')}"
    if alert.source == "tiktok_book":
        return f"title={alert.subject_title!r}"
    return f"source={alert.source} title={alert.subject_title!r}"


def _alert_source_label(alert: DetectedAlert) -> str:
    return _ALERT_SOURCE_LABELS.get(alert.source, alert.source)


def _alert_cooldown_days(alert: DetectedAlert) -> int:
    try:
        return _ALERT_COOLDOWN_DAYS_BY_SOURCE[alert.source]
    except KeyError as exc:
        raise ValueError(f"Unsupported alert cooldown source: {alert.source}") from exc


def _find_existing_kindle_alert(alert: DetectedAlert) -> dict[str, object] | None:
    if alert.source != "kindle":
        return None

    asin = str(alert.source_ref.get("asin") or "").strip()
    if not asin:
        return None

    window_start = alert.detected_date - timedelta(days=KINDLE_ALERT_COOLDOWN_DAYS)
    rows = execute_query(
        """
        SELECT id, status
        FROM discovery_alert
        WHERE source = 'kindle'
          AND source_ref->>'asin' = %s
          AND COALESCE(spike_metric, '') = COALESCE(%s, '')
          AND detected_date >= %s
          AND detected_date <= %s
        ORDER BY detected_date DESC, id DESC
        LIMIT 1
        """,
        (
            asin,
            alert.spike_metric,
            window_start,
            alert.detected_date,
        ),
    )
    if not rows:
        return None
    return dict(rows[0])


def _find_existing_tiktok_book_alert(alert: DetectedAlert) -> dict[str, object] | None:
    if alert.source != "tiktok_book" or alert.subject_type != "book":
        return None

    title_key = _normalized_alert_text(alert.subject_title)
    if not title_key:
        return None

    author_key = _normalized_alert_text(alert.subject_author)
    window_start = alert.detected_date - timedelta(days=TIKTOK_BOOK_ALERT_COOLDOWN_DAYS)
    rows = execute_query(
        """
        SELECT id, status
        FROM discovery_alert
        WHERE source = 'tiktok_book'
          AND subject_type = 'book'
          AND TRIM(LOWER(REGEXP_REPLACE(subject_title, '\\s+', ' ', 'g'))) = %s
          AND TRIM(LOWER(REGEXP_REPLACE(COALESCE(subject_author, ''), '\\s+', ' ', 'g'))) = %s
          AND COALESCE(spike_metric, '') = COALESCE(%s, '')
          AND detected_date >= %s
          AND detected_date <= %s
        ORDER BY detected_date DESC, id DESC
        LIMIT 1
        """,
        (
            title_key,
            author_key,
            alert.spike_metric,
            window_start,
            alert.detected_date,
        ),
    )
    if not rows:
        return None
    return dict(rows[0])


def _find_existing_alert(alert: DetectedAlert) -> dict[str, object] | None:
    return _find_existing_kindle_alert(alert) or _find_existing_tiktok_book_alert(alert)


def _update_existing_alert(alert_id: int, alert: DetectedAlert) -> None:
    execute_write(
        """
        UPDATE discovery_alert
        SET alert_type = %s,
            subject_type = %s,
            subject_title = %s,
            subject_author = %s,
            source_ref = %s::jsonb,
            spike_metric = %s,
            current_value = %s,
            avg_7d = %s,
            avg_30d = %s,
            improvement = %s,
            details = %s::jsonb,
            corroboration = %s::jsonb,
            detected_date = %s,
            updated_at = NOW()
        WHERE id = %s
        """,
        (
            alert.alert_type,
            alert.subject_type,
            alert.subject_title,
            alert.subject_author,
            json.dumps(alert.source_ref),
            alert.spike_metric,
            alert.current_value,
            alert.avg_7d,
            alert.avg_30d,
            alert.improvement,
            json.dumps(alert.details),
            json.dumps(alert.corroboration),
            alert.detected_date,
            alert_id,
        ),
    )


def store_unified_alert(alert: DetectedAlert):
    existing_alert = _find_existing_alert(alert)
    if existing_alert is not None:
        existing_alert_id = int(existing_alert["id"])
        existing_status = str(existing_alert.get("status") or "new").strip().lower()
        if existing_status in _SUPPRESSED_ALERT_STATUSES:
            logger.info(
                "Suppressing duplicate %s alert for %s within %s-day cooldown; prior alert %s is %s",
                _alert_source_label(alert),
                _alert_dedupe_label(alert),
                _alert_cooldown_days(alert),
                existing_alert_id,
                existing_status,
            )
            return existing_alert_id

        logger.info(
            "Refreshing duplicate %s alert for %s within %s-day cooldown; reusing alert %s with status=%s",
            _alert_source_label(alert),
            _alert_dedupe_label(alert),
            _alert_cooldown_days(alert),
            existing_alert_id,
            existing_status,
        )
        _update_existing_alert(existing_alert_id, alert)

        if alert.corroboration:
            try:
                from engine.triage import triage_alert

                triage_alert(
                    existing_alert_id,
                    alert.corroboration,
                    alert.source,
                    origin=_alert_origin_payload(alert),
                    persist_corroboration=alert.corroboration,
                )
            except Exception as e:
                logger.warning("Triage failed for alert %s: %s", existing_alert_id, e)

        return existing_alert_id

    rows = execute_write(
        """
        INSERT INTO discovery_alert
            (source, alert_type, subject_type, subject_title, subject_author,
             source_ref, spike_metric, current_value, avg_7d, avg_30d,
             improvement, details, corroboration, detected_date, status)
        VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s)
        ON CONFLICT (source, subject_title, source_ref, COALESCE(spike_metric, ''), detected_date)
        DO UPDATE SET
            current_value = EXCLUDED.current_value,
            avg_7d = EXCLUDED.avg_7d,
            avg_30d = EXCLUDED.avg_30d,
            improvement = EXCLUDED.improvement,
            details = EXCLUDED.details,
            corroboration = EXCLUDED.corroboration,
            updated_at = NOW()
        RETURNING id
        """,
        (
            alert.source,
            alert.alert_type,
            alert.subject_type,
            alert.subject_title,
            alert.subject_author,
            json.dumps(alert.source_ref),
            alert.spike_metric,
            alert.current_value,
            alert.avg_7d,
            alert.avg_30d,
            alert.improvement,
            json.dumps(alert.details),
            json.dumps(alert.corroboration),
            alert.detected_date,
            alert.status,
        ),
    )
    alert_id = rows[0]["id"] if rows else None

    if alert_id and alert.corroboration:
        try:
            from engine.triage import triage_alert

            triage_alert(
                alert_id,
                alert.corroboration,
                alert.source,
                origin=_alert_origin_payload(alert),
            )
        except Exception as e:
            logger.warning("Triage failed for alert %s: %s", alert_id, e)

    return alert_id


def corroborate(title, author=None):
    from engine.corroboration import (
        corroborate_google_trends,
        corroborate_reddit,
        corroborate_wikipedia,
    )

    results = {}

    gt = corroborate_google_trends(title, author)
    if gt:
        results["google_trends"] = gt

    wiki = corroborate_wikipedia(title)
    if wiki:
        results["wikipedia"] = wiki

    reddit = corroborate_reddit(title)
    if reddit:
        results["reddit"] = reddit

    from config.settings import ENSEMBLEDATA_API_TOKEN

    if ENSEMBLEDATA_API_TOKEN:
        try:
            from sources.instagram import fetch_keyword_posts as ig_search

            ig_results = ig_search(title)
            if ig_results:
                users = []
                for item in ig_results:
                    user = item.get("user", {})
                    if user.get("username"):
                        users.append(
                            {
                                "username": user["username"],
                                "follower_count": user.get("follower_count", 0),
                            }
                        )
                if users:
                    results["instagram"] = {
                        "related_accounts": len(users),
                        "top_accounts": sorted(
                            users, key=lambda x: x["follower_count"], reverse=True
                        )[:5],
                    }
        except Exception as e:
            logger.warning("Instagram corroboration failed for %s: %s", title, e)

    return results
