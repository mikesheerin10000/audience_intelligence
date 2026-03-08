from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter

from api.helpers import _safe_query

router = APIRouter()


def _momentum_label(change_pct: float | None) -> str:
    if change_pct is None:
        return "No prior data"
    if change_pct >= 1.0:
        return f"Surging (+{change_pct * 100:.0f}%)"
    if change_pct >= 0.5:
        return f"Accelerating (+{change_pct * 100:.0f}%)"
    if change_pct >= 0.2:
        return f"Heating up (+{change_pct * 100:.0f}%)"
    if change_pct >= 0.05:
        return f"Growing (+{change_pct * 100:.0f}%)"
    if change_pct >= -0.05:
        return "Steady"
    if change_pct >= -0.2:
        return f"Cooling ({change_pct * 100:.0f}%)"
    return f"Declining ({change_pct * 100:.0f}%)"


def _bsr_label(bsr: float | None) -> str:
    if bsr is None:
        return "No BSR data"
    bsr = int(bsr)
    if bsr <= 1000:
        return f"#{bsr:,} -- Top seller"
    if bsr <= 5000:
        return f"#{bsr:,} -- Strong"
    if bsr <= 20000:
        return f"#{bsr:,} -- Moderate"
    if bsr <= 100000:
        return f"#{bsr:,} -- Niche"
    return f"#{bsr:,} -- Deep catalog"


@router.get("/api/dashboard/summary")
def dashboard_summary():
    today = date.today()
    week_ago = today - timedelta(days=7)

    topics = _safe_query(
        """
        SELECT tw.topic_id AS id,
               t.display_name,
               COALESCE(kc.category_name, t.category) AS category,
               t.subcategory,
               t.status,
               tw.last_seen_at
        FROM topic_watchlist tw
        JOIN topic t ON t.id = tw.topic_id
        LEFT JOIN LATERAL (
            SELECT da.details->>'category_name' AS category_name
            FROM discovery_alert da
            WHERE da.source = 'kindle'
              AND da.topic_id = t.id
            ORDER BY da.detected_date DESC
            LIMIT 1
        ) kc ON TRUE
        WHERE tw.is_active = TRUE
          AND t.status IN ('active', 'watching')
        ORDER BY tw.sort_order ASC, t.display_name ASC
        """
    )

    if not topics:
        return {
            "topics": [],
            "whats_new": [],
            "new_alert_count": 0,
            "summary_line": "No IPs tracked yet.",
        }

    topic_ids = [t["id"] for t in topics]

    scores = _safe_query(
        """
        WITH latest AS (
            SELECT DISTINCT ON (topic_id)
                   topic_id, score_date, composite_score, platform_count
            FROM topic_score
            WHERE topic_id = ANY(%s)
            ORDER BY topic_id, score_date DESC
        ),
        prior AS (
            SELECT l.topic_id,
                   (SELECT ts.composite_score
                    FROM topic_score ts
                    WHERE ts.topic_id = l.topic_id
                      AND ts.score_date <= l.score_date - INTERVAL '7 days'
                    ORDER BY ts.score_date DESC
                    LIMIT 1
                   ) AS score_prior
            FROM latest l
        )
        SELECT l.topic_id, l.composite_score, l.platform_count, l.score_date,
               p.score_prior,
               CASE WHEN p.score_prior IS NOT NULL AND p.score_prior > 0
                    THEN (l.composite_score - p.score_prior) / p.score_prior
                    ELSE NULL
               END AS change_pct
        FROM latest l
        LEFT JOIN prior p ON p.topic_id = l.topic_id
        """,
        [topic_ids],
    )
    score_map = {r["topic_id"]: r for r in scores}

    bsr_now = _safe_query(
        """
        SELECT topic_id, MIN(metric_value) AS best_bsr
        FROM signal_snapshot
        WHERE topic_id = ANY(%s)
          AND source = 'kindle'
          AND (metric_name = 'bsr' OR metric_name LIKE 'bsr_%%')
          AND metric_name NOT LIKE '%%_cat_%%'
          AND snapshot_date >= %s
        GROUP BY topic_id
        """,
        [topic_ids, today - timedelta(days=3)],
    )
    bsr_map = {
        r["topic_id"]: float(r["best_bsr"])
        for r in bsr_now
        if r.get("best_bsr") is not None
    }

    last_updated = _safe_query(
        """
        SELECT topic_id, MAX(snapshot_date) AS max_date
        FROM signal_snapshot
        WHERE topic_id = ANY(%s)
        GROUP BY topic_id
        """,
        [topic_ids],
    )
    updated_map = {r["topic_id"]: str(r["max_date"]) for r in last_updated}

    active_sources = _safe_query(
        """
        SELECT topic_id, COUNT(DISTINCT source) AS n
        FROM signal_snapshot
        WHERE topic_id = ANY(%s)
          AND snapshot_date >= %s
        GROUP BY topic_id
        """,
        [topic_ids, today - timedelta(days=14)],
    )
    source_count_map = {r["topic_id"]: int(r["n"]) for r in active_sources}

    enriched = []
    for t in topics:
        tid = t["id"]
        sc = score_map.get(tid, {})
        bsr = bsr_map.get(tid)
        change_pct = sc.get("change_pct")
        change_pct_f = float(change_pct) if change_pct is not None else None
        enriched.append(
            {
                "id": tid,
                "display_name": t["display_name"],
                "category": t["category"],
                "subcategory": t["subcategory"],
                "composite_score": float(sc["composite_score"])
                if sc.get("composite_score") is not None
                else None,
                "platform_count": int(sc["platform_count"])
                if sc.get("platform_count") is not None
                else 0,
                "active_sources": source_count_map.get(tid, 0),
                "score_change_pct": change_pct_f,
                "momentum": _momentum_label(change_pct_f),
                "best_bsr": bsr,
                "bsr_label": _bsr_label(bsr),
                "last_updated": updated_map.get(tid),
                "last_seen_at": str(t["last_seen_at"])
                if t.get("last_seen_at")
                else None,
            }
        )

    enriched.sort(key=lambda x: x["composite_score"] or 0, reverse=True)

    new_alerts = _safe_query(
        """
        SELECT da.id, da.source, da.subject_title, da.subject_author,
               da.spike_metric, da.improvement, da.detected_date,
               da.topic_id, da.alert_type
        FROM discovery_alert da
        WHERE da.status = 'new'
          AND da.detected_date >= %s
        ORDER BY da.detected_date DESC, da.improvement DESC NULLS LAST
        LIMIT 10
        """,
        [week_ago],
    )

    metric_changes = _safe_query(
        """
        WITH latest AS (
            SELECT DISTINCT ON (ss.topic_id, ss.source, ss.metric_name)
                   ss.topic_id, t.display_name, ss.source, ss.metric_name,
                   ss.metric_value, ss.snapshot_date
            FROM signal_snapshot ss
            JOIN topic t ON t.id = ss.topic_id
            WHERE ss.topic_id = ANY(%s)
              AND ss.metric_name IN (
                'interest_over_time', 'posts_per_day_avg', 'page_views',
                'posts_per_day', 'new_works', 'new_reviews_sampled'
              )
            ORDER BY ss.topic_id, ss.source, ss.metric_name, ss.snapshot_date DESC
        ),
        prior AS (
            SELECT DISTINCT ON (ss.topic_id, ss.source, ss.metric_name)
                   ss.topic_id, ss.source, ss.metric_name, ss.metric_value
            FROM signal_snapshot ss
            WHERE ss.topic_id = ANY(%s)
              AND ss.metric_name IN (
                'interest_over_time', 'posts_per_day_avg', 'page_views',
                'posts_per_day', 'new_works', 'new_reviews_sampled'
              )
              AND ss.snapshot_date <= %s
              AND ss.snapshot_date >= %s
            ORDER BY ss.topic_id, ss.source, ss.metric_name, ss.snapshot_date DESC
        )
        SELECT l.topic_id, l.display_name, l.source, l.metric_name,
               l.metric_value AS current_val,
               p.metric_value AS prior_val
        FROM latest l
        JOIN prior p ON p.topic_id = l.topic_id
                    AND p.source = l.source
                    AND p.metric_name = l.metric_name
        WHERE p.metric_value > 0
          AND l.metric_value IS NOT NULL
          AND (l.metric_value / p.metric_value) >= 2.0
        """,
        [topic_ids, topic_ids, week_ago, week_ago - timedelta(days=7)],
    )

    whats_new = []
    for r in metric_changes:
        ratio = float(r["current_val"]) / float(r["prior_val"])
        if ratio >= 5.0:
            signal_level = "Breakout signal"
        elif ratio >= 2.5:
            signal_level = "Early but rising"
        else:
            signal_level = "Worth watching"
        source_label = r["source"].replace("_", " ").title()
        whats_new.append(
            {
                "topic_id": r["topic_id"],
                "display_name": r["display_name"],
                "headline": f"{signal_level}: {r['display_name']} -- {source_label} is {ratio:.1f}x its level from last week",
                "source": r["source"],
                "signal_level": signal_level,
            }
        )
    for a in new_alerts[:5]:
        imp_val = a.get("improvement")
        imp_f = float(imp_val) if imp_val else 0
        imp = f" (+{imp_f * 100:.0f}%)" if imp_val else ""
        if imp_f >= 2.0:
            signal_level = "Breakout signal"
        elif imp_f >= 0.5:
            signal_level = "Early but rising"
        else:
            signal_level = "New signal"
        whats_new.append(
            {
                "topic_id": a.get("topic_id"),
                "display_name": a["subject_title"],
                "headline": f"{signal_level}: {a['subject_title']}{imp}",
                "source": a["source"],
                "signal_level": signal_level,
            }
        )

    surging = sum(
        1
        for t in enriched
        if t["score_change_pct"] is not None and t["score_change_pct"] >= 0.2
    )
    cooling = sum(
        1
        for t in enriched
        if t["score_change_pct"] is not None and t["score_change_pct"] <= -0.2
    )
    parts = [f"Tracking {len(enriched)} IPs"]
    if surging:
        parts.append(f"{surging} heating up")
    if cooling:
        parts.append(f"{cooling} cooling off")
    if new_alerts:
        parts.append(f"{len(new_alerts)} new alerts this week")
    summary_line = " / ".join(parts)

    return {
        "topics": enriched,
        "whats_new": whats_new[:8],
        "new_alert_count": len(new_alerts),
        "summary_line": summary_line,
    }
