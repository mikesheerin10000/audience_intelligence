from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter

from api.helpers import _safe_query

router = APIRouter()

SOURCE_LABELS = {
    "kindle": "Kindle",
    "tiktok": "TikTok",
    "reddit": "Reddit",
    "google_trends": "Google Trends",
    "wikipedia": "Wikipedia",
    "ao3": "AO3",
    "goodreads": "Goodreads",
    "tumblr": "Tumblr",
    "amazon_reviews": "Amazon Reviews",
    "bluesky": "Bluesky",
    "openlibrary": "Open Library",
    "tmdb": "TMDB",
    "google_books": "Google Books",
    "arctic_shift": "Arctic Shift",
}


def _interpret_metric(
    source: str,
    metric_name: str,
    current: float,
    avg_7d: float | None,
    avg_30d: float | None,
) -> str:
    if avg_30d and avg_30d > 0 and avg_7d is not None:
        ratio = avg_7d / avg_30d
        if ratio >= 3.0:
            return f"Spiking -- {ratio:.1f}x its 30-day average"
        if ratio >= 2.0:
            return f"Surging at {ratio:.1f}x its 30-day average"
        if ratio >= 1.5:
            return f"Up {((ratio - 1) * 100):.0f}% vs 30-day average"
        if ratio >= 1.1:
            return f"Slightly above average (+{((ratio - 1) * 100):.0f}%)"
        if ratio >= 0.9:
            return "At typical levels"
        if ratio >= 0.5:
            return f"Below average ({((1 - ratio) * 100):.0f}% down)"
        return "Significantly below baseline"

    if source == "kindle" and metric_name.startswith("bsr"):
        bsr = int(current)
        if bsr <= 500:
            return "Bestseller territory"
        if bsr <= 2000:
            return "Top seller in category"
        if bsr <= 10000:
            return "Solid mid-list performance"
        if bsr <= 50000:
            return "Moderate sales activity"
        return "Low sales activity"

    if source == "google_trends":
        if current >= 80:
            return "Near peak search interest"
        if current >= 50:
            return "Strong search interest"
        if current >= 25:
            return "Moderate search interest"
        if current >= 10:
            return "Low but detectable interest"
        return "Minimal search activity"

    if source == "reddit":
        if "subscriber" in metric_name:
            if current >= 50000:
                return "Large, established community"
            if current >= 10000:
                return "Active community"
            if current >= 1000:
                return "Growing community"
            return "Small but forming"
        if "posts" in metric_name:
            if current >= 20:
                return "Very active discussion"
            if current >= 5:
                return "Regular discussion"
            if current >= 1:
                return "Some discussion"
            return "Quiet"

    if source == "wikipedia":
        if current >= 10000:
            return "Very high public interest"
        if current >= 2000:
            return "Above-average curiosity"
        if current >= 500:
            return "Moderate page views"
        return "Baseline traffic"

    if source == "ao3":
        if current >= 50:
            return "Active fandom creation"
        if current >= 10:
            return "Growing fan works"
        if current >= 1:
            return "Some fan engagement"
        return "No new works"

    if source == "goodreads":
        if metric_name == "avg_rating":
            if current >= 4.5:
                return "Excellent reader rating"
            if current >= 4.0:
                return "Strong reader rating"
            if current >= 3.5:
                return "Solid reader rating"
            if current > 0:
                return "Mixed reader rating"
            return "No reader rating yet"
        if current >= 100:
            return "Heavy reader discussion"
        if current >= 20:
            return "Active reviews"
        if current >= 5:
            return "Some reader activity"
        return "Minimal reviews"

    if source == "tmdb":
        if metric_name == "popularity":
            if current >= 100:
                return "Trending -- high audience attention"
            if current >= 30:
                return "Above-average visibility"
            if current >= 10:
                return "Moderate interest"
            return "Low visibility"
        if metric_name == "vote_count":
            if current >= 1000:
                return "Well-known title"
            if current >= 100:
                return "Building audience"
            return "Early-stage awareness"

    if source == "google_books":
        if metric_name == "ratings_count":
            if current >= 10000:
                return "Widely rated"
            if current >= 1000:
                return "Well-reviewed"
            if current >= 100:
                return "Some reader ratings"
            return "Few ratings"

    if source == "arctic_shift":
        if "posts" in metric_name:
            if current >= 20:
                return "Very active discussion"
            if current >= 5:
                return "Regular discussion"
            if current >= 1:
                return "Some discussion"
            return "Quiet"

    if source == "bluesky":
        if "likes" in metric_name or "reposts" in metric_name:
            if current >= 100:
                return "Strong engagement"
            if current >= 20:
                return "Moderate engagement"
            return "Light engagement"

    return ""


@router.get("/api/topics/{topic_id}/interpretations")
def topic_interpretations(topic_id: int):
    today = date.today()
    cutoff_30d = today - timedelta(days=30)

    latest = _safe_query(
        """
        SELECT DISTINCT ON (source, metric_name)
               source, metric_name, metric_value, snapshot_date, metadata
        FROM signal_snapshot
        WHERE topic_id = %s
        ORDER BY source, metric_name, snapshot_date DESC
        """,
        [topic_id],
    )

    avgs = _safe_query(
        """
        SELECT source, metric_name,
               AVG(metric_value) AS avg_7d
        FROM signal_snapshot
        WHERE topic_id = %s
          AND snapshot_date >= %s
        GROUP BY source, metric_name
        """,
        [topic_id, today - timedelta(days=7)],
    )
    avg_7d_map = {
        (r["source"], r["metric_name"]): float(r["avg_7d"])
        for r in avgs
        if r["avg_7d"] is not None
    }

    avgs_30 = _safe_query(
        """
        SELECT source, metric_name,
               AVG(metric_value) AS avg_30d
        FROM signal_snapshot
        WHERE topic_id = %s
          AND snapshot_date >= %s
        GROUP BY source, metric_name
        """,
        [topic_id, cutoff_30d],
    )
    avg_30d_map = {
        (r["source"], r["metric_name"]): float(r["avg_30d"])
        for r in avgs_30
        if r["avg_30d"] is not None
    }

    interpretations = {}
    for row in latest:
        source = row["source"]
        metric = row["metric_name"]
        val = row["metric_value"]
        if val is None:
            continue
        val_f = float(val)
        a7 = avg_7d_map.get((source, metric))
        a30 = avg_30d_map.get((source, metric))

        interp = _interpret_metric(source, metric, val_f, a7, a30)
        if not interp:
            continue

        key = source
        if source == "kindle" and metric.startswith("review_count"):
            key = "amazon_reviews"

        if key not in interpretations or _is_better_metric(
            key, metric, interpretations.get(key, {}).get("metric_name", "")
        ):
            interpretations[key] = {
                "source": source,
                "metric_name": metric,
                "current_value": val_f,
                "avg_7d": a7,
                "avg_30d": a30,
                "interpretation": interp,
                "ratio_vs_30d": round(a7 / a30, 2) if a7 and a30 and a30 > 0 else None,
            }

    return {"interpretations": interpretations}


METRIC_PRIORITY = {
    "kindle": ["bsr", "top10_churn_rate"],
    "tiktok": ["posts_per_day", "avg_views"],
    "reddit": ["posts_per_day_avg", "dedicated_posts_per_day", "subscriber_count"],
    "google_trends": ["interest_over_time"],
    "wikipedia": ["page_views"],
    "ao3": ["new_works"],
    "goodreads": [
        "new_reviews_sampled",
        "total_reviews",
        "total_ratings",
        "avg_rating",
    ],
    "tumblr": ["posts_per_day"],
    "amazon_reviews": ["review_count"],
    "bluesky": ["posts_per_day", "total_likes", "total_reposts"],
    "openlibrary": [
        "want_to_read_count",
        "currently_reading_count",
        "already_read_count",
    ],
    "tmdb": ["popularity", "vote_count", "vote_avg"],
    "google_books": ["ratings_count", "average_rating"],
    "arctic_shift": ["posts_per_day", "mention_posts_per_day", "comments_per_post_avg"],
}


def _is_better_metric(source: str, new_metric: str, existing_metric: str) -> bool:
    prefs = METRIC_PRIORITY.get(source, [])
    new_idx = next(
        (i for i, p in enumerate(prefs) if new_metric.startswith(p)), len(prefs)
    )
    old_idx = next(
        (i for i, p in enumerate(prefs) if existing_metric.startswith(p)), len(prefs)
    )
    return new_idx < old_idx
