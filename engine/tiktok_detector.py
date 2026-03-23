import logging
from datetime import date, timedelta

from db.connection import execute_query, execute_write

logger = logging.getLogger(__name__)

MIN_IMPROVEMENT = 0.5
MIN_VELOCITY_RATIO = 1.5
SPIKE_METRICS = ["post_count", "avg_views", "avg_likes"]


def _mean(values):
    if not values:
        return 0.0
    return sum(values) / len(values)


def get_group_daily_aggregates(group_id, as_of_date, days=90):
    start_date = as_of_date - timedelta(days=days)
    rows = execute_query(
        """
        SELECT snapshot_date,
               SUM(post_count) as post_count,
               AVG(avg_views) as avg_views,
               AVG(avg_likes) as avg_likes,
               SUM(unique_creators) as unique_creators,
               SUM(total_views) as total_views
        FROM tiktok_hashtag_daily
        WHERE group_id = %s
          AND snapshot_date <= %s
          AND snapshot_date >= %s
        GROUP BY snapshot_date
        ORDER BY snapshot_date ASC
        """,
        (group_id, as_of_date, start_date),
    )
    return rows


def detect_spikes_for_group(group_id, group_name, as_of_date=None):
    if as_of_date is None:
        as_of_date = date.today()

    history = get_group_daily_aggregates(group_id, as_of_date)
    if len(history) < 3:
        logger.info(
            "Group '%s': only %d data points, skipping", group_name, len(history)
        )
        return []

    alerts = []
    for metric in SPIKE_METRICS:
        values_7d = [
            float(r[metric])
            for r in history
            if r["snapshot_date"] >= as_of_date - timedelta(days=7)
            and r[metric] is not None
        ]
        values_30d = [
            float(r[metric])
            for r in history
            if r["snapshot_date"] >= as_of_date - timedelta(days=30)
            and r[metric] is not None
        ]

        if not values_7d or not values_30d:
            continue

        avg_7d = _mean(values_7d)
        avg_30d = _mean(values_30d)

        if avg_30d <= 0:
            continue

        improvement = (avg_7d - avg_30d) / avg_30d

        if improvement < MIN_IMPROVEMENT:
            continue

        velocity_ratio = avg_7d / avg_30d
        if velocity_ratio < MIN_VELOCITY_RATIO:
            continue

        current_value = values_7d[-1] if values_7d else avg_7d

        logger.info(
            "TikTok spike: group '%s' metric=%s | 7d=%.1f 30d=%.1f (%.0f%% improvement)",
            group_name,
            metric,
            avg_7d,
            avg_30d,
            improvement * 100,
        )

        alerts.append(
            {
                "group_id": group_id,
                "group_name": group_name,
                "spike_metric": metric,
                "current_value": round(current_value, 2),
                "avg_7d": round(avg_7d, 2),
                "avg_30d": round(avg_30d, 2),
                "improvement": round(improvement, 4),
                "detected_date": as_of_date,
            }
        )

    return alerts


def _fetch_top_posts_for_group(group_id, as_of_date):
    start = as_of_date - timedelta(days=7)
    rows = execute_query(
        """
        SELECT tiktok_id, author_id, author_name, description,
               play_count, digg_count, hashtag, post_date
        FROM tiktok_post
        WHERE group_id = %s AND post_date >= %s AND post_date <= %s
        ORDER BY play_count DESC
        LIMIT 5
        """,
        (group_id, start, as_of_date),
    )
    return [
        {
            "id": r["tiktok_id"],
            "author": r["author_id"] or r["author_name"] or "",
            "desc": (r["description"] or "")[:200],
            "views": r["play_count"],
            "likes": r["digg_count"],
            "hashtag": r["hashtag"],
        }
        for r in rows
    ]


def store_alert(alert, top_posts=None, corroboration=None):
    import json

    from engine.base_detector import DetectedAlert, store_unified_alert

    execute_write(
        """
        INSERT INTO tiktok_spike_alert
            (group_id, spike_metric, current_value, avg_7d, avg_30d,
             improvement, top_posts, detected_date, status)
        VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, 'new')
        ON CONFLICT DO NOTHING
        """,
        (
            alert["group_id"],
            alert["spike_metric"],
            alert["current_value"],
            alert["avg_7d"],
            alert["avg_30d"],
            alert["improvement"],
            json.dumps(top_posts or []),
            alert["detected_date"],
        ),
    )

    store_unified_alert(
        DetectedAlert(
            source="tiktok_group",
            alert_type="hashtag_spike",
            subject_type="hashtag_group",
            subject_title=alert["group_name"],
            source_ref={"group_id": alert["group_id"]},
            spike_metric=alert["spike_metric"],
            current_value=alert["current_value"],
            avg_7d=alert["avg_7d"],
            avg_30d=alert["avg_30d"],
            improvement=alert["improvement"],
            details={"top_posts": top_posts or []},
            corroboration=corroboration or {},
            detected_date=alert["detected_date"],
        )
    )


def detect_spikes_all(as_of_date=None):
    if as_of_date is None:
        as_of_date = date.today()

    groups = execute_query(
        "SELECT id, name FROM tiktok_hashtag_group WHERE tracked = TRUE"
    )
    all_alerts = []
    for group in groups:
        alerts = detect_spikes_for_group(group["id"], group["name"], as_of_date)
        all_alerts.extend(alerts)
    return all_alerts


def run_detection(group_id=None, as_of_date=None, corroborate=True):
    if as_of_date is None:
        as_of_date = date.today()

    if group_id:
        rows = execute_query(
            "SELECT id, name FROM tiktok_hashtag_group WHERE id = %s", [group_id]
        )
        if not rows:
            logger.warning("Group %s not found", group_id)
            return []
        groups = rows
    else:
        groups = execute_query(
            "SELECT id, name FROM tiktok_hashtag_group WHERE tracked = TRUE"
        )

    all_alerts = []
    for group in groups:
        alerts = detect_spikes_for_group(group["id"], group["name"], as_of_date)
        top_posts = (
            _fetch_top_posts_for_group(group["id"], as_of_date) if alerts else []
        )
        for alert in alerts:
            corr = {}
            if corroborate:
                try:
                    from engine.corroboration import corroborate_spike

                    corr = corroborate_spike(
                        None, alert["group_name"], None
                    )
                    logger.info(
                        "  Corroboration for %s: %s",
                        alert["group_name"],
                        list(corr.keys()) if corr else "none",
                    )
                except Exception as e:
                    logger.warning(
                        "Corroboration failed for %s: %s", alert["group_name"], e
                    )
            store_alert(alert, top_posts=top_posts, corroboration=corr)
        all_alerts.extend(alerts)

    logger.info(
        "TikTok spike detection complete: %d alerts across %d groups",
        len(all_alerts),
        len(groups),
    )
    return all_alerts
