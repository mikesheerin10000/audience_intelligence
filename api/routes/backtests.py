from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, Query

from api.helpers import _safe_query

router = APIRouter()


BACKTEST_TOPICS = {
    636: {
        "name": "Heated Rivalry",
        "genre": "M/M Romance",
        "inflection": "Show premiered Nov 2025",
        "inflection_date": "2025-11-28",
    },
    637: {
        "name": "Fourth Wing",
        "genre": "Fantasy/Romance",
        "inflection": "Amazon adaptation announced Oct 2023",
        "inflection_date": "2023-10-15",
        "start_date": "2022-09-01",
    },
    638: {
        "name": "ACOTAR",
        "genre": "Fantasy/Romance",
        "inflection": "Hulu announced Mar 2021",
        "inflection_date": "2021-03-01",
        "start_date": "2015-05-01",
    },
    639: {
        "name": "The Last of Us",
        "genre": "Gaming/TV",
        "inflection": "HBO show announced Mar 2020",
        "inflection_date": "2020-03-05",
    },
    640: {
        "name": "Daisy Jones & The Six",
        "genre": "Historical Fiction",
        "inflection": "Show premiered Mar 2023",
        "inflection_date": "2023-03-03",
    },
    641: {
        "name": "The Queen's Gambit",
        "genre": "Chess/Drama",
        "inflection": "Netflix miniseries Oct 2020",
        "inflection_date": "2020-10-23",
    },
    642: {
        "name": "The Witcher",
        "genre": "Fantasy/Gaming",
        "inflection": "Netflix series Dec 2019",
        "inflection_date": "2019-12-20",
    },
    643: {
        "name": "Salt Fat Acid Heat",
        "genre": "Food/Cooking",
        "inflection": "Netflix docuseries Oct 2018",
        "inflection_date": "2018-10-11",
    },
    644: {
        "name": "The Home Edit",
        "genre": "Home/Organization",
        "inflection": "Netflix show Sep 2020",
        "inflection_date": "2020-09-09",
    },
    645: {
        "name": "Virgin River",
        "genre": "Contemporary Romance",
        "inflection": "Netflix series Dec 2019",
        "inflection_date": "2019-12-06",
    },
    646: {
        "name": "It Ends With Us",
        "genre": "Contemporary Romance",
        "inflection": "Film released Aug 2024",
        "inflection_date": "2024-08-09",
    },
    647: {
        "name": "Bridgerton",
        "genre": "Historical Romance",
        "inflection": "Netflix series Dec 2020",
        "inflection_date": "2020-12-25",
    },
}


@router.get("/api/backtests/topics")
def backtest_topics():
    return {"items": [{"topic_id": k, **v} for k, v in BACKTEST_TOPICS.items()]}


@router.get("/api/backtests/{topic_id:int}")
def backtest_topic(topic_id: int):
    if topic_id not in BACKTEST_TOPICS:
        raise HTTPException(status_code=404, detail="Topic not found")

    def series(sql: str, params=None):
        return _safe_query(sql, params)

    broader = series(
        """
        SELECT ss1.snapshot_date,
               ss1.metric_value as posts_per_day,
               COALESCE(ss2.metric_value, 0) as comments_per_post
        FROM signal_snapshot ss1
        LEFT JOIN signal_snapshot ss2
          ON ss1.topic_id = ss2.topic_id
          AND ss1.snapshot_date = ss2.snapshot_date
          AND ss2.source = 'reddit'
          AND ss2.metric_name = 'comments_per_post_avg'
        WHERE ss1.topic_id = %s
          AND ss1.source = 'reddit'
          AND ss1.metric_name = 'posts_per_day_avg'
        ORDER BY ss1.snapshot_date ASC
        """,
        [topic_id],
    )

    dedicated = series(
        """
        SELECT ss1.snapshot_date,
               ss1.metric_value as posts_per_day,
               COALESCE(ss2.metric_value, 0) as comments_per_post
        FROM signal_snapshot ss1
        LEFT JOIN signal_snapshot ss2
          ON ss1.topic_id = ss2.topic_id
          AND ss1.snapshot_date = ss2.snapshot_date
          AND ss2.source = 'reddit'
          AND ss2.metric_name = 'dedicated_comments_per_post'
        WHERE ss1.topic_id = %s
          AND ss1.source = 'reddit'
          AND ss1.metric_name = 'dedicated_posts_per_day'
        ORDER BY ss1.snapshot_date ASC
        """,
        [topic_id],
    )

    google_trends = series(
        """
        SELECT snapshot_date, metric_value as interest
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'google_trends'
          AND metric_name = 'interest_over_time'
        ORDER BY snapshot_date ASC
        """,
        [topic_id],
    )

    wikipedia = series(
        """
        SELECT snapshot_date, metric_value as views
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'wikipedia'
          AND metric_name = 'page_views'
        ORDER BY snapshot_date ASC
        """,
        [topic_id],
    )

    ao3 = series(
        """
        SELECT snapshot_date, metric_value as new_works
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'ao3'
          AND metric_name = 'new_works'
        ORDER BY snapshot_date ASC
        """,
        [topic_id],
    )

    goodreads = series(
        """
        SELECT snapshot_date, metric_value as reviews
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'goodreads'
          AND metric_name = 'new_reviews_sampled'
        ORDER BY snapshot_date ASC
        """,
        [topic_id],
    )

    tumblr = series(
        """
        SELECT snapshot_date, metric_value as posts
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'tumblr'
          AND metric_name = 'posts_per_day'
        ORDER BY snapshot_date ASC
        """,
        [topic_id],
    )

    kindle = series(
        """
        SELECT snapshot_date, MIN(metric_value) as best_bsr
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'kindle'
          AND metric_name LIKE 'bsr_%%'
          AND metric_name NOT LIKE '%%_cat_%%'
        GROUP BY snapshot_date
        ORDER BY snapshot_date ASC
        """,
        [topic_id],
    )

    kindle_categories = series(
        """
        SELECT DISTINCT metadata->>'category_id' as cat_id,
               metadata->>'category_name' as cat_name,
               COUNT(*) as n
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'kindle'
          AND metric_name LIKE '%%_cat_%%'
          AND metadata->>'category_id' IS NOT NULL
        GROUP BY metadata->>'category_id', metadata->>'category_name'
        ORDER BY n DESC
        """,
        [topic_id],
    )

    gr_stats_rows = series(
        """
        SELECT metric_name, metric_value
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'goodreads'
          AND metric_name IN ('total_ratings', 'total_reviews', 'avg_rating')
        ORDER BY snapshot_date DESC
        """,
        [topic_id],
    )
    gr_stats = (
        {r["metric_name"]: r["metric_value"] for r in gr_stats_rows}
        if gr_stats_rows
        else {}
    )

    return {
        "meta": BACKTEST_TOPICS[topic_id],
        "series": {
            "broader": broader,
            "dedicated": dedicated,
            "google_trends": google_trends,
            "wikipedia": wikipedia,
            "ao3": ao3,
            "goodreads": goodreads,
            "tumblr": tumblr,
            "kindle": kindle,
        },
        "kindle_categories": kindle_categories,
        "goodreads_stats": gr_stats,
    }


@router.get("/api/backtests/{topic_id:int}/kindle-category")
def backtest_kindle_category(topic_id: int, cat_id: str):
    rows = _safe_query(
        """
        SELECT snapshot_date, MIN(metric_value) as best_bsr
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'kindle'
          AND metric_name LIKE %s
        GROUP BY snapshot_date
        ORDER BY snapshot_date ASC
        """,
        [topic_id, f"%_cat_{cat_id}"],
    )
    return {"items": rows}


# --- Time Machine ---
# Guided walkthrough of backtested topics. Uses signal_snapshot BSR data
# (available for all 12 topics) rather than kindle_ranking.


@router.get("/api/time-machine/topics")
def time_machine_topics():
    topic_ids = list(BACKTEST_TOPICS.keys())

    date_ranges = _safe_query(
        """
        SELECT topic_id,
               MIN(snapshot_date) as min_date,
               MAX(snapshot_date) as max_date
        FROM signal_snapshot
        WHERE topic_id = ANY(%s) AND source = 'kindle'
        GROUP BY topic_id
        """,
        [topic_ids],
    )
    source_rows = _safe_query(
        """
        SELECT topic_id, array_agg(DISTINCT source ORDER BY source) as sources
        FROM signal_snapshot
        WHERE topic_id = ANY(%s)
        GROUP BY topic_id
        """,
        [topic_ids],
    )

    dr_map = {r["topic_id"]: r for r in date_ranges}
    src_map = {r["topic_id"]: r["sources"] or [] for r in source_rows}

    items = []
    for tid, meta in BACKTEST_TOPICS.items():
        dr = dr_map.get(tid, {})
        min_d = dr.get("min_date")
        max_d = dr.get("max_date")
        items.append(
            {
                "topic_id": tid,
                **meta,
                "kindle_min_date": str(min_d) if min_d else None,
                "kindle_max_date": str(max_d) if max_d else None,
                "sources": src_map.get(tid, []),
            }
        )
    return {"items": items}


@router.get("/api/time-machine/{topic_id}/context")
def time_machine_context(topic_id: int):
    if topic_id not in BACKTEST_TOPICS:
        raise HTTPException(status_code=404, detail="Topic not in backtest set")

    meta = BACKTEST_TOPICS[topic_id]

    date_range = _safe_query(
        """
        SELECT MIN(snapshot_date) as min_date, MAX(snapshot_date) as max_date
        FROM signal_snapshot WHERE topic_id = %s
        """,
        [topic_id],
    )
    min_d = (
        date_range[0]["min_date"] if date_range and date_range[0]["min_date"] else None
    )
    max_d = (
        date_range[0]["max_date"] if date_range and date_range[0]["max_date"] else None
    )

    # Kindle subcategories this topic appears in
    kindle_categories = _safe_query(
        """
        SELECT DISTINCT metadata->>'category_id' as cat_id,
               metadata->>'category_name' as cat_name,
               COUNT(*) as n
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'kindle'
          AND metric_name LIKE '%%_cat_%%'
          AND metadata->>'category_id' IS NOT NULL
        GROUP BY metadata->>'category_id', metadata->>'category_name'
        ORDER BY n DESC
        """,
        [topic_id],
    )

    # Notable dates: inflection + any dates where BSR dropped significantly
    notable_dates = []
    if meta.get("inflection_date"):
        notable_dates.append(
            {
                "date": meta["inflection_date"],
                "label": meta["inflection"],
                "type": "inflection",
            }
        )

    return {
        "meta": meta,
        "date_range": {
            "min": str(min_d) if min_d else None,
            "max": str(max_d) if max_d else None,
        },
        "kindle_categories": kindle_categories,
        "notable_dates": notable_dates,
    }


@router.get("/api/time-machine/{topic_id}/bsr")
def time_machine_bsr(topic_id: int, as_of: str = Query(...), days: int = Query(180)):
    if topic_id not in BACKTEST_TOPICS:
        raise HTTPException(status_code=404, detail="Topic not in backtest set")

    try:
        as_of_date = date.fromisoformat(as_of)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Invalid date format: {as_of!r}")
    start_date = as_of_date - timedelta(days=days)

    # Overall BSR (best across all ASINs)
    overall = _safe_query(
        """
        SELECT snapshot_date, MIN(metric_value) as best_bsr
        FROM signal_snapshot
        WHERE topic_id = %s AND source = 'kindle'
          AND metric_name LIKE 'bsr_%%'
          AND metric_name NOT LIKE '%%_cat_%%'
          AND snapshot_date >= %s AND snapshot_date <= %s
        GROUP BY snapshot_date
        ORDER BY snapshot_date
        """,
        [topic_id, start_date, as_of_date],
    )

    # Per-subcategory BSR
    by_category = _safe_query(
        """
        SELECT metadata->>'category_name' as cat_name,
               snapshot_date,
               MIN(metric_value) as bsr
        FROM signal_snapshot
        WHERE topic_id = %s AND source = 'kindle'
          AND metric_name LIKE '%%_cat_%%'
          AND snapshot_date >= %s AND snapshot_date <= %s
          AND metadata->>'category_name' IS NOT NULL
        GROUP BY metadata->>'category_name', snapshot_date
        ORDER BY metadata->>'category_name', snapshot_date
        """,
        [topic_id, start_date, as_of_date],
    )

    # Compute spike stats from overall BSR
    spike = None
    if len(overall) >= 7:
        bsr_values = [
            float(r["best_bsr"]) for r in overall if r["best_bsr"] is not None
        ]
        recent_7d = [
            float(r["best_bsr"])
            for r in overall
            if r["best_bsr"] is not None
            and r["snapshot_date"] >= as_of_date - timedelta(days=7)
        ]
        recent_30d = [
            float(r["best_bsr"])
            for r in overall
            if r["best_bsr"] is not None
            and r["snapshot_date"] >= as_of_date - timedelta(days=30)
        ]
        if recent_7d and recent_30d:
            avg_7d = sum(recent_7d) / len(recent_7d)
            avg_30d = sum(recent_30d) / len(recent_30d)
            current_bsr = bsr_values[-1]
            improvement = (avg_30d - avg_7d) / avg_30d if avg_30d > 0 else 0
            spike = {
                "bsr_current": round(current_bsr),
                "bsr_7d_avg": round(avg_7d, 1),
                "bsr_30d_avg": round(avg_30d, 1),
                "bsr_improvement": round(improvement, 4),
            }

    review_counts = _safe_query(
        """
        SELECT metric_name, snapshot_date, metric_value
        FROM signal_snapshot
        WHERE topic_id = %s AND source = 'kindle'
          AND metric_name LIKE 'review_count_%%'
          AND snapshot_date >= %s AND snapshot_date <= %s
        ORDER BY snapshot_date
        """,
        [topic_id, start_date, as_of_date],
    )

    return {
        "overall": overall,
        "by_category": by_category,
        "review_counts": review_counts,
        "spike": spike,
    }


@router.get("/api/time-machine/{topic_id}/signals")
def time_machine_signals(topic_id: int, as_of: str = Query(...), days: int = Query(90)):
    from engine.cross_platform import compute_composite_score
    from engine.spike_detector import compute_all_velocities

    try:
        as_of_date = date.fromisoformat(as_of)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Invalid date format: {as_of!r}")
    start_date = as_of_date - timedelta(days=days)

    metrics = _safe_query(
        """
        SELECT source, metric_name, snapshot_date, metric_value, metadata
        FROM signal_snapshot
        WHERE topic_id = %s AND snapshot_date >= %s AND snapshot_date <= %s
          AND source != 'kindle'
        ORDER BY source, metric_name, snapshot_date
        """,
        [topic_id, start_date, as_of_date],
    )

    velocities = compute_all_velocities(topic_id, as_of_date)

    composite = compute_composite_score(topic_id, as_of_date)
    composite["score_date"] = str(composite["score_date"])

    return {"metrics": metrics, "velocities": velocities, "composite": composite}
