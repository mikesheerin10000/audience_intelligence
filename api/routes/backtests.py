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
    gr_stats = {r["metric_name"]: r["metric_value"] for r in gr_stats_rows} if gr_stats_rows else {}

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


@router.get("/api/time-machine/categories")
def time_machine_categories():
    rows = _safe_query(
        """
        SELECT kc.id, kc.category_name, kc.category_path,
               MIN(kr.snapshot_date) as min_date,
               MAX(kr.snapshot_date) as max_date,
               COUNT(DISTINCT kr.snapshot_date) as days_with_data,
               COUNT(DISTINCT kr.book_id) as books_tracked
        FROM kindle_category kc
        JOIN kindle_ranking kr ON kr.category_id = kc.id
        GROUP BY kc.id, kc.category_name, kc.category_path
        HAVING COUNT(DISTINCT kr.snapshot_date) >= 90
        ORDER BY COUNT(DISTINCT kr.snapshot_date) DESC
        """
    )
    items = []
    for r in rows:
        items.append({
            "id": r["id"],
            "category_name": r["category_name"],
            "category_path": r["category_path"],
            "min_date": str(r["min_date"]),
            "max_date": str(r["max_date"]),
            "days_with_data": r["days_with_data"],
            "books_tracked": r["books_tracked"],
        })
    return {"items": items}


@router.get("/api/time-machine/category/{category_id}/date-range")
def time_machine_date_range(category_id: int):
    row = _safe_query(
        "SELECT MIN(snapshot_date) as min_date, MAX(snapshot_date) as max_date FROM kindle_ranking WHERE category_id = %s",
        [category_id],
    )
    min_date = row[0]["min_date"] if row and row[0]["min_date"] else None
    max_date = row[0]["max_date"] if row and row[0]["max_date"] else None

    notable_dates = []
    alert_dates = _safe_query(
        """
        SELECT DISTINCT detected_date
        FROM kindle_bsr_alert
        WHERE category_id = %s
        ORDER BY detected_date
        """,
        [category_id],
    )
    for r in alert_dates:
        notable_dates.append({"date": str(r["detected_date"]), "label": f"BSR spike {r['detected_date']}"})

    return {
        "date_range": {"min": str(min_date) if min_date else None, "max": str(max_date) if max_date else None},
        "notable_dates": notable_dates,
    }


@router.get("/api/time-machine/category/{category_id}/detect")
def time_machine_detect(category_id: int, as_of: str = Query(...)):
    from engine.bsr_detector import detect_bsr_spikes_all_subcategories

    as_of_date = date.fromisoformat(as_of)
    alerts = detect_bsr_spikes_all_subcategories(category_id, as_of_date)

    for alert in alerts:
        alert["detected_date"] = str(alert["detected_date"])
        topic_link = _safe_query(
            "SELECT topic_id FROM kindle_bsr_alert WHERE asin = %s AND topic_id IS NOT NULL LIMIT 1",
            [alert["asin"]],
        )
        alert["topic_id"] = topic_link[0]["topic_id"] if topic_link else None

    return {"alerts": alerts}


@router.get("/api/time-machine/book/{book_id}/bsr-timeline")
def time_machine_bsr_timeline(book_id: int, category_id: int = Query(...), as_of: str = Query(...)):
    from engine.bsr_detector import get_book_bsr_history

    as_of_date = date.fromisoformat(as_of)
    history = get_book_bsr_history(book_id, category_id, as_of_date, days=90)

    timeline = [
        {"snapshot_date": str(r["snapshot_date"]), "bsr": int(r["bsr"]), "price": float(r["price"]) if r.get("price") else None}
        for r in history
    ]
    return {"timeline": timeline}


@router.get("/api/time-machine/{topic_id}/signals")
def time_machine_signals(topic_id: int, as_of: str = Query(...), days: int = Query(90)):
    from engine.spike_detector import compute_all_velocities
    from engine.cross_platform import compute_composite_score

    as_of_date = date.fromisoformat(as_of)
    start_date = as_of_date - timedelta(days=days)

    metrics = _safe_query(
        """
        SELECT source, metric_name, snapshot_date, metric_value
        FROM signal_snapshot
        WHERE topic_id = %s AND snapshot_date >= %s AND snapshot_date <= %s
        ORDER BY source, metric_name, snapshot_date
        """,
        [topic_id, start_date, as_of_date],
    )

    velocities = compute_all_velocities(topic_id, as_of_date)

    composite = compute_composite_score(topic_id, as_of_date)
    composite["score_date"] = str(composite["score_date"])

    return {"metrics": metrics, "velocities": velocities, "composite": composite}
