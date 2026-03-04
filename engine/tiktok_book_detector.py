import logging
from datetime import date, timedelta

from db.connection import execute_query
from engine.base_detector import DetectedAlert, store_unified_alert

logger = logging.getLogger(__name__)

MIN_IMPROVEMENT = 0.5
MIN_VELOCITY_RATIO = 1.5
MIN_POSTS_7D = 2


def _mean(values):
    if not values:
        return 0.0
    return sum(values) / len(values)


def get_book_daily_activity(book_title, as_of_date, days=90):
    start_date = as_of_date - timedelta(days=days)
    rows = execute_query(
        """
        SELECT post_date as snapshot_date,
               COUNT(*) as post_count,
               SUM(play_count) as total_views,
               AVG(play_count) as avg_views,
               AVG(digg_count) as avg_likes
        FROM tiktok_post
        WHERE book_title = %s
          AND post_date <= %s
          AND post_date >= %s
        GROUP BY post_date
        ORDER BY post_date ASC
        """,
        (book_title, as_of_date, start_date),
    )
    return rows


def detect_spiking_books(as_of_date=None, store_alerts=False):
    if as_of_date is None:
        as_of_date = date.today()

    books = execute_query(
        """
        SELECT DISTINCT book_title, MAX(book_author) as book_author
        FROM tiktok_book_mention
        GROUP BY book_title
        """
    )

    spiking = []

    for book in books:
        title = book["book_title"]
        history = get_book_daily_activity(title, as_of_date)
        if len(history) < 3:
            continue

        for metric in ["post_count", "total_views"]:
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

            if metric == "post_count" and sum(values_7d) < MIN_POSTS_7D:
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

            groups = execute_query(
                """
                SELECT DISTINCT g.id, g.name
                FROM tiktok_book_mention bm
                JOIN tiktok_hashtag_group g ON g.id = bm.group_id
                WHERE bm.book_title = %s
                """,
                [title],
            )
            group_names = [g["name"] for g in groups]
            group_ids = [g["id"] for g in groups]

            spike_result = {
                "book_title": title,
                "book_author": book["book_author"],
                "spike_metric": metric,
                "current_value": round(values_7d[-1] if values_7d else avg_7d, 2),
                "avg_7d": round(avg_7d, 2),
                "avg_30d": round(avg_30d, 2),
                "improvement": round(improvement, 4),
                "velocity_ratio": round(velocity_ratio, 2),
                "group_names": group_names,
                "detected_date": as_of_date.isoformat(),
            }
            spiking.append(spike_result)

            if store_alerts:
                try:
                    store_unified_alert(
                        DetectedAlert(
                            source="tiktok_book",
                            alert_type="book_mention_spike",
                            subject_type="book",
                            subject_title=title,
                            subject_author=book["book_author"],
                            source_ref={"book_title": title, "group_ids": group_ids},
                            spike_metric=metric,
                            current_value=spike_result["current_value"],
                            avg_7d=spike_result["avg_7d"],
                            avg_30d=spike_result["avg_30d"],
                            improvement=spike_result["improvement"],
                            details={
                                "velocity_ratio": spike_result["velocity_ratio"],
                                "group_names": group_names,
                            },
                            detected_date=as_of_date,
                        )
                    )
                except Exception as e:
                    logger.warning(
                        "Failed to write unified alert for book %s: %s", title, e
                    )

            break

    spiking.sort(key=lambda x: x["improvement"], reverse=True)
    return spiking
