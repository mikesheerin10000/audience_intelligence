from datetime import datetime, timezone

from engine import topic_corroboration


def test_build_current_topic_corroboration_summarizes_tracked_sources():
    rows = [
        {
            "source": "google_trends",
            "metric_name": "interest_7d_avg",
            "metric_value": 58.0,
            "metadata": {"keyword": "Fourth Wing"},
            "snapshot_date": "2026-04-05",
            "captured_at": datetime(2026, 4, 5, 2, 5, tzinfo=timezone.utc),
        },
        {
            "source": "google_trends",
            "metric_name": "interest_over_time",
            "metric_value": 71.0,
            "metadata": {"keyword": "Fourth Wing"},
            "snapshot_date": "2026-04-05",
            "captured_at": datetime(2026, 4, 5, 2, 5, tzinfo=timezone.utc),
        },
        {
            "source": "google_trends",
            "metric_name": "related_rising_count",
            "metric_value": 4.0,
            "metadata": {"keyword": "Fourth Wing"},
            "snapshot_date": "2026-04-05",
            "captured_at": datetime(2026, 4, 5, 2, 5, tzinfo=timezone.utc),
        },
        {
            "source": "reddit",
            "metric_name": "posts_per_day_avg",
            "metric_value": 6.0,
            "metadata": {
                "communities": [
                    "fantasyromance",
                    "romancebooks",
                    "booksthatfeellikethis",
                ],
            },
            "snapshot_date": "2026-04-05",
            "captured_at": datetime(2026, 4, 5, 2, 10, tzinfo=timezone.utc),
        },
        {
            "source": "reddit",
            "metric_name": "community_count",
            "metric_value": 3.0,
            "metadata": {
                "communities": [
                    "fantasyromance",
                    "romancebooks",
                    "booksthatfeellikethis",
                ],
            },
            "snapshot_date": "2026-04-05",
            "captured_at": datetime(2026, 4, 5, 2, 10, tzinfo=timezone.utc),
        },
        {
            "source": "wikipedia",
            "metric_name": "page_views",
            "metric_value": 1800.0,
            "metadata": {"articles": ["Fourth_Wing"]},
            "snapshot_date": "2026-04-04",
            "captured_at": datetime(2026, 4, 5, 2, 15, tzinfo=timezone.utc),
        },
        {
            "source": "goodreads",
            "metric_name": "total_reviews",
            "metric_value": 9412.0,
            "metadata": {"book_id": "61431922"},
            "snapshot_date": "2026-04-05",
            "captured_at": datetime(2026, 4, 5, 2, 20, tzinfo=timezone.utc),
        },
        {
            "source": "goodreads",
            "metric_name": "total_ratings",
            "metric_value": 512881.0,
            "metadata": {"book_id": "61431922"},
            "snapshot_date": "2026-04-05",
            "captured_at": datetime(2026, 4, 5, 2, 20, tzinfo=timezone.utc),
        },
        {
            "source": "goodreads",
            "metric_name": "avg_rating",
            "metric_value": 4.58,
            "metadata": {"book_id": "61431922"},
            "snapshot_date": "2026-04-05",
            "captured_at": datetime(2026, 4, 5, 2, 20, tzinfo=timezone.utc),
        },
    ]

    payload = topic_corroboration.build_current_topic_corroboration(rows)

    assert payload["current_corroboration_updated_at"] == "2026-04-05T02:20:00+00:00"
    assert payload["current_corroboration"] == {
        "google_trends": {
            "recent_avg": 58.0,
            "current_interest": 71.0,
            "related_rising_count": 4,
            "matched_query": "Fourth Wing",
            "snapshot_date": "2026-04-05",
            "source_api": "tracked_signal_snapshot",
        },
        "reddit": {
            "recent_posts": 6.0,
            "unique_subreddits": 3,
            "subreddits": ["fantasyromance", "romancebooks", "booksthatfeellikethis"],
            "snapshot_date": "2026-04-05",
            "source_api": "tracked_signal_snapshot",
        },
        "wikipedia": {
            "avg_daily_views": 1800.0,
            "matched_page": "Fourth_Wing",
            "snapshot_date": "2026-04-04",
            "source_api": "tracked_signal_snapshot",
        },
        "goodreads": {
            "total_reviews": 9412,
            "total_ratings": 512881,
            "avg_rating": 4.58,
            "signal_strength": "supporting",
            "snapshot_date": "2026-04-05",
            "source_api": "tracked_signal_snapshot",
        },
    }


def test_build_current_topic_corroboration_omits_empty_sources():
    rows = [
        {
            "source": "google_trends",
            "metric_name": "interest_7d_avg",
            "metric_value": 0.0,
            "metadata": {},
            "snapshot_date": "2026-04-05",
            "captured_at": datetime(2026, 4, 5, 2, 5, tzinfo=timezone.utc),
        },
        {
            "source": "reddit",
            "metric_name": "community_count",
            "metric_value": 0.0,
            "metadata": {"communities": []},
            "snapshot_date": "2026-04-05",
            "captured_at": datetime(2026, 4, 5, 2, 10, tzinfo=timezone.utc),
        },
    ]

    payload = topic_corroboration.build_current_topic_corroboration(rows)

    assert payload == {
        "current_corroboration": None,
        "current_corroboration_updated_at": "2026-04-05T02:10:00+00:00",
    }
