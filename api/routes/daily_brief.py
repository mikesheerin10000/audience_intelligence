from __future__ import annotations

import logging
from datetime import date, timedelta

from fastapi import APIRouter, Query
from pydantic import BaseModel

from api.helpers import _safe_query

logger = logging.getLogger(__name__)

router = APIRouter()


METRIC_COLUMNS = {
    ("wikipedia", "page_views"): "Wiki views/day",
    ("reddit", "posts_per_day_avg"): "Reddit posts/day",
    ("google_trends", "interest_over_time"): "Google interest",
    ("ao3", "new_works"): "AO3 works/mo",
    ("goodreads", "new_reviews_sampled"): "GR reviews/mo",
    ("tumblr", "posts_per_day"): "Tumblr posts/day",
}


def _fmt(val: float) -> str:
    if val is None:
        return "-"
    if val >= 10000:
        return f"{val:,.0f}"
    if val >= 100:
        return f"{val:,.0f}"
    if val >= 1:
        return f"{val:.1f}"
    return f"{val:.2f}"


def build_metric_alerts(latest_rows, prior_rows, kindle_now, kindle_prior):
    latest_map = {
        (r["topic_id"], r["source"], r["metric_name"]): r for r in latest_rows
    }
    prior_map = {(r["topic_id"], r["source"], r["metric_name"]): r for r in prior_rows}

    kindle_now_map = {
        r["topic_id"]: float(r["best_bsr"])
        for r in kindle_now
        if r.get("best_bsr") is not None
    }
    kindle_prior_map = {
        r["topic_id"]: float(r["best_bsr"])
        for r in kindle_prior
        if r.get("best_bsr") is not None
    }

    topic_names = {r["topic_id"]: r.get("display_name") for r in latest_rows}

    alerts = []
    alerted_topics = set()

    for (tid, source, metric), curr in latest_map.items():
        name = topic_names.get(tid, f"Topic {tid}")
        curr_val = (
            float(curr["metric_value"]) if curr["metric_value"] is not None else None
        )
        if curr_val is None or curr_val == 0:
            continue

        prev = prior_map.get((tid, source, metric))
        if prev and prev["metric_value"] is not None:
            prev_val = float(prev["metric_value"])
            if prev_val > 0 and curr_val / prev_val >= 2.0:
                col_label = METRIC_COLUMNS.get((source, metric), f"{source}/{metric}")
                alerts.append(
                    {
                        "type": "score_spike",
                        "topic_id": tid,
                        "headline": f"{name}: {col_label} {_fmt(curr_val)}, was {_fmt(prev_val)}",
                        "detail": f"{curr_val / prev_val:.1f}x increase over 7 days",
                    }
                )
                alerted_topics.add(tid)
        elif prev is None:
            col_label = METRIC_COLUMNS.get((source, metric), f"{source}/{metric}")
            alerts.append(
                {
                    "type": "new_platform",
                    "topic_id": tid,
                    "headline": f"{name}: new signal on {source.replace('_', ' ').title()}",
                    "detail": f"{col_label}: {_fmt(curr_val)}",
                }
            )
            alerted_topics.add(tid)

    try:
        breakouts = _safe_query(
            """
            SELECT ss.topic_id, t.display_name
            FROM signal_snapshot ss
            JOIN topic t ON t.id = ss.topic_id
            WHERE ss.metric_name = 'breakout_flag'
              AND ss.source = 'google_trends'
              AND (ss.metric_value >= 1 OR ss.metadata->>'growth_label' = 'Breakout')
              AND ss.snapshot_date >= %s
              AND t.status = 'active'
            """,
            [date.today() - timedelta(days=7)],
        )
        for b in breakouts:
            alerts.append(
                {
                    "type": "breakout",
                    "topic_id": b["topic_id"],
                    "headline": f"{b['display_name']}: Google Trends BREAKOUT",
                    "detail": "Search interest flagged as breakout in the last 7 days",
                }
            )
            alerted_topics.add(b["topic_id"])
    except Exception:
        logger.warning("Failed to query breakout signals", exc_info=True)

    for tid, bsr_now in kindle_now_map.items():
        bsr_prev = kindle_prior_map.get(tid)
        if bsr_prev and bsr_prev > 0 and bsr_now < bsr_prev * 0.5:
            name = topic_names.get(tid, f"Topic {tid}")
            alerts.append(
                {
                    "type": "score_spike",
                    "topic_id": tid,
                    "headline": f"{name}: Kindle BSR improved to #{bsr_now:,.0f}",
                    "detail": f"Was #{bsr_prev:,.0f} a week ago ({(1 - bsr_now / bsr_prev) * 100:.0f}% improvement)",
                }
            )
            alerted_topics.add(tid)

    return alerts, alerted_topics


@router.get("/api/daily-brief/metrics")
def daily_brief_metrics(topic_ids: str, days: int = Query(7, ge=1, le=30)):
    ids = [int(x) for x in topic_ids.split(",") if x.strip().isdigit()][:100]
    if not ids:
        return {
            "latest_metrics": [],
            "prior_metrics": [],
            "kindle_bsr_now": {},
            "kindle_bsr_prior": {},
            "latest_scores": {},
            "latest_snapshot_dates": {},
            "alerts": [],
            "alerted_topics": [],
        }

    latest_rows = _safe_query(
        """
        SELECT DISTINCT ON (ss.topic_id, ss.source, ss.metric_name)
               ss.topic_id, t.display_name, ss.source, ss.metric_name,
               ss.metric_value, ss.snapshot_date
        FROM signal_snapshot ss
        JOIN topic t ON t.id = ss.topic_id
        WHERE ss.topic_id = ANY(%s)
          AND t.status = 'active'
          AND ss.metric_name IN (
            'page_views', 'posts_per_day_avg', 'interest_over_time',
            'new_works', 'new_reviews_sampled', 'posts_per_day'
          )
        ORDER BY ss.topic_id, ss.source, ss.metric_name, ss.snapshot_date DESC
        """,
        [ids],
    )

    cutoff = date.today() - timedelta(days=max(14, days * 2))
    target = date.today() - timedelta(days=days)
    prior_rows = _safe_query(
        """
        SELECT DISTINCT ON (ss.topic_id, ss.source, ss.metric_name)
               ss.topic_id, ss.source, ss.metric_name,
               ss.metric_value, ss.snapshot_date
        FROM signal_snapshot ss
        JOIN topic t ON t.id = ss.topic_id
        WHERE ss.topic_id = ANY(%s)
          AND t.status = 'active'
          AND ss.metric_name IN (
            'page_views', 'posts_per_day_avg', 'interest_over_time',
            'new_works', 'new_reviews_sampled', 'posts_per_day'
          )
          AND ss.snapshot_date <= %s
          AND ss.snapshot_date >= %s
        ORDER BY ss.topic_id, ss.source, ss.metric_name, ss.snapshot_date DESC
        """,
        [ids, target, cutoff],
    )

    latest_scores_rows = _safe_query(
        """
        WITH latest AS (
            SELECT DISTINCT ON (topic_id)
                   topic_id, score_date, composite_score, composite_rank, platform_count
            FROM topic_score
            WHERE topic_id = ANY(%s)
            ORDER BY topic_id, score_date DESC
        ),
        prior AS (
            SELECT l.topic_id,
                   (
                     SELECT ts.composite_score
                     FROM topic_score ts
                     WHERE ts.topic_id = l.topic_id
                       AND ts.score_date <= l.score_date - (%s * INTERVAL '1 day')
                     ORDER BY ts.score_date DESC
                     LIMIT 1
                   ) AS score_prior
            FROM latest l
        )
        SELECT l.*, p.score_prior,
               CASE
                 WHEN p.score_prior IS NULL THEN NULL
                 ELSE (l.composite_score - p.score_prior)
               END AS score_change,
               CASE
                 WHEN p.score_prior IS NULL OR p.score_prior = 0 THEN NULL
                 ELSE (l.composite_score - p.score_prior) / p.score_prior
               END AS score_change_pct
        FROM latest l
        JOIN prior p ON p.topic_id = l.topic_id
        """,
        [ids, days],
    )
    latest_scores = {r["topic_id"]: r for r in latest_scores_rows}

    latest_snapshot_rows = _safe_query(
        """
        SELECT topic_id, MAX(snapshot_date) as max_date
        FROM signal_snapshot
        WHERE topic_id = ANY(%s)
        GROUP BY topic_id
        """,
        [ids],
    )
    latest_snapshot_dates = {r["topic_id"]: r["max_date"] for r in latest_snapshot_rows}

    kindle_now_rows = _safe_query(
        """
        SELECT topic_id, MIN(metric_value) as best_bsr
        FROM signal_snapshot
        WHERE topic_id = ANY(%s)
          AND source = 'kindle' AND metric_name LIKE 'bsr_%%'
          AND metric_name NOT LIKE '%%_cat_%%'
          AND snapshot_date = (
              SELECT MAX(snapshot_date) FROM signal_snapshot WHERE source = 'kindle'
          )
        GROUP BY topic_id
        """,
        [ids],
    )
    kindle_prior_rows = _safe_query(
        """
        WITH latest AS (
            SELECT MAX(snapshot_date) as d FROM signal_snapshot WHERE source = 'kindle'
        )
        SELECT topic_id, MIN(metric_value) as best_bsr
        FROM signal_snapshot, latest
        WHERE topic_id = ANY(%s)
          AND source = 'kindle' AND metric_name LIKE 'bsr_%%'
          AND metric_name NOT LIKE '%%_cat_%%'
          AND snapshot_date <= latest.d - INTERVAL '7 days'
          AND snapshot_date >= latest.d - INTERVAL '14 days'
        GROUP BY topic_id
        """,
        [ids],
    )

    alerts, alerted_topics = build_metric_alerts(
        latest_rows, prior_rows, kindle_now_rows, kindle_prior_rows
    )

    return {
        "latest_metrics": latest_rows,
        "prior_metrics": prior_rows,
        "kindle_bsr_now": {r["topic_id"]: r["best_bsr"] for r in kindle_now_rows},
        "kindle_bsr_prior": {r["topic_id"]: r["best_bsr"] for r in kindle_prior_rows},
        "latest_scores": latest_scores,
        "latest_snapshot_dates": latest_snapshot_dates,
        "alerts": alerts,
        "alerted_topics": list(alerted_topics),
    }


@router.get("/api/daily-brief/inbox")
def daily_brief_inbox(limit: int = Query(20, ge=1, le=100)):
    inbox = _safe_query(
        """
        SELECT da.id, da.status, da.detected_date,
               da.current_value AS bsr_current,
               da.avg_30d AS bsr_30d_avg,
               da.improvement AS bsr_improvement,
               da.source_ref->>'asin' AS asin,
               da.topic_id,
               da.subject_title AS title,
               da.subject_author AS author,
               da.details->>'category_name' AS category_name
        FROM discovery_alert da
        WHERE da.source = 'kindle'
          AND da.status IN ('new', 'investigating')
        ORDER BY da.status ASC, da.detected_date DESC, da.improvement DESC NULLS LAST
        LIMIT %s
        """,
        [limit],
    )
    gt = _safe_query(
        """
        SELECT topic_title, growth_label, query_category, discovery_date
        FROM google_trends_discovery
        WHERE topic_id IS NULL
        ORDER BY discovery_date DESC
        LIMIT %s
        """,
        [min(limit, 20)],
    )
    yt = _safe_query(
        """
        SELECT video_title as topic_title, search_query as query_category, discovery_date
        FROM youtube_discovery
        WHERE topic_id IS NULL
        ORDER BY discovery_date DESC
        LIMIT %s
        """,
        [min(limit, 20)],
    )
    return {"kindle": inbox, "google_trends": gt, "youtube": yt}


class SparklineRequest(BaseModel):
    topic_id: int
    source: str
    metric_name: str
    days: int = 90


@router.post("/api/metrics/sparkline")
def sparkline(payload: SparklineRequest):
    rows = _safe_query(
        """
        SELECT snapshot_date, metric_value
        FROM signal_snapshot
        WHERE topic_id = %s AND source = %s AND metric_name = %s
          AND snapshot_date >= %s
        ORDER BY snapshot_date ASC
        """,
        [
            payload.topic_id,
            payload.source,
            payload.metric_name,
            date.today() - timedelta(days=payload.days),
        ],
    )
    return {"items": rows}
