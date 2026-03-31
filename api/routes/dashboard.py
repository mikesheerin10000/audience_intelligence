from __future__ import annotations

import json
import threading
import time
from datetime import date, timedelta

from fastapi import APIRouter
from pydantic import BaseModel, Field

from api.helpers import _safe_query, _safe_write

router = APIRouter()

_cache: dict[str, tuple[float, object]] = {}
_cache_lock = threading.Lock()
_CACHE_TTL = 30
DASHBOARD_ALERT_WINDOW_DAYS = 30
_DASHBOARD_FINDINGS_LIMIT = 15
_WEB_INTEL_ELIGIBLE_SOURCES = {"kindle", "tiktok_book"}
_WEB_INTEL_MAX_ALERT_IDS = 25
_LOW_SIGNAL_AI_BRIEF_PHRASES = (
    "not a cultural moment",
    "industry noise",
    "background noise",
    "not a mainstream cultural breakout",
)


class DashboardWebIntelRefreshRequest(BaseModel):
    alert_ids: list[int] = Field(
        default_factory=list, max_length=_WEB_INTEL_MAX_ALERT_IDS
    )


def _cached(key: str, ttl: int, fn):
    now = time.monotonic()
    with _cache_lock:
        entry = _cache.get(key)
        if entry and now - entry[0] < ttl:
            return entry[1]
    result = fn()
    with _cache_lock:
        _cache[key] = (now, result)
    return result


def _invalidate_dashboard_cache():
    with _cache_lock:
        _cache.pop("dashboard_summary", None)


def _normalize_dict(value) -> dict[str, object]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _fetch_web_intel(title: str, author: str | None) -> dict[str, object] | None:
    from engine.corroboration import corroborate_web_intel

    payload = corroborate_web_intel(title, author)
    return payload if isinstance(payload, dict) else None


def _persist_alert_web_intel(alert_id: int, web_intel: dict[str, object]) -> None:
    _safe_write(
        """
        UPDATE discovery_alert
        SET corroboration = COALESCE(corroboration, '{}'::jsonb) || %s::jsonb,
            updated_at = NOW()
        WHERE id = %s
        """,
        [json.dumps({"web_intel": web_intel}), alert_id],
    )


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


def _normalized_finding_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.lower().split())


def _finding_book_key(finding: dict[str, object]) -> tuple[str, str]:
    title = _normalized_finding_text(
        finding.get("book_title") or finding.get("subject_title")
    )
    author = _normalized_finding_text(finding.get("subject_author"))
    return title, author


def _finding_source_scores(finding: dict[str, object]) -> dict[str, float]:
    payload = _normalize_dict(finding.get("triage_source_scores"))
    scores: dict[str, float] = {}
    for key, value in payload.items():
        try:
            scores[key] = float(value)
        except (TypeError, ValueError):
            continue
    return scores


def _has_dashboard_broader_signal(source_scores: dict[str, float]) -> bool:
    # Some older rows and test fixtures do not persist triage_source_scores.
    # Treat missing scores as eligible rather than hiding potentially real
    # findings behind incomplete historical metadata.
    if not source_scores:
        return True
    return (
        source_scores.get("google_trends", 0.0) >= 3.0
        or source_scores.get("wikipedia", 0.0) >= 2.4
        or source_scores.get("tiktok", 0.0) >= 3.0
        or source_scores.get("instagram", 0.0) >= 3.0
    )


def _ai_brief_marks_low_signal(ai_digest: object) -> bool:
    normalized = _normalized_finding_text(ai_digest)
    if not normalized:
        return False
    return any(phrase in normalized for phrase in _LOW_SIGNAL_AI_BRIEF_PHRASES)


def _finding_detected_date(finding: dict[str, object]) -> date | None:
    value = finding.get("detected_date")
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _dashboard_priority(finding: dict[str, object], today: date) -> float:
    score = float(finding.get("corroboration_score") or 0.0)
    improvement = max(float(finding.get("improvement") or 0.0), 0.0)
    days_old = 30
    detected_date = _finding_detected_date(finding)
    if detected_date is not None:
        days_old = max((today - detected_date).days, 0)

    priority = score
    priority += min(improvement, 2.0) * 5.0
    priority += max(0, 14 - days_old) * 0.5
    return round(priority, 1)


def _curate_dashboard_findings(
    findings: list[dict[str, object]], *, today: date
) -> list[dict[str, object]]:
    ranked = []
    for finding in findings:
        source_scores = _finding_source_scores(finding)
        # Triage already demotes weak-breadth findings, but keep a defensive
        # dashboard gate so older alerts triaged before recalibration and rows
        # with partial persisted data cannot flood the shortlist.
        if not _has_dashboard_broader_signal(source_scores):
            continue
        if _ai_brief_marks_low_signal(finding.get("ai_digest")):
            continue
        ranked.append(
            (
                _dashboard_priority(finding, today),
                finding,
            )
        )

    ranked.sort(
        key=lambda item: (
            item[0],
            float(item[1].get("corroboration_score") or 0.0),
            _finding_detected_date(item[1]) or date.min,
        ),
        reverse=True,
    )

    deduped: list[dict[str, object]] = []
    seen_keys: set[tuple[str, str]] = set()
    for _priority, finding in ranked:
        key = _finding_book_key(finding)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        deduped.append(finding)
        if len(deduped) >= _DASHBOARD_FINDINGS_LIMIT:
            break
    return deduped


def _build_summary():
    today = date.today()
    dashboard_cutoff = today - timedelta(days=DASHBOARD_ALERT_WINDOW_DAYS)
    week_ago = today - timedelta(days=7)

    # Single query: topics + latest kindle category (subquery instead of LATERAL)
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
        LEFT JOIN (
            SELECT DISTINCT ON (topic_id)
                   topic_id, details->>'category_name' AS category_name
            FROM discovery_alert
            WHERE source = 'kindle'
            ORDER BY topic_id, detected_date DESC
        ) kc ON kc.topic_id = t.id
        WHERE tw.is_active = TRUE
          AND t.status IN ('active', 'watching')
        ORDER BY tw.sort_order ASC, t.display_name ASC
        """
    )

    if not topics:
        return {
            "topics": [],
            "portfolio_signals": [],
            "new_discoveries": [],
            "new_alert_count": 0,
            "summary_line": "No IPs tracked yet.",
        }

    topic_ids = [t["id"] for t in topics]

    # Scores: get latest per topic, then find prior score anchored to each
    # topic's own latest score_date (not a global cutoff).
    # Uses a LATERAL join only on the small latest-per-topic result set (N rows,
    # not the full topic_score table), so this is N index seeks, not a scan.
    scores = _safe_query(
        """
        WITH latest AS (
            SELECT DISTINCT ON (topic_id)
                   topic_id, composite_score, platform_count, score_date
            FROM topic_score
            WHERE topic_id = ANY(%s)
            ORDER BY topic_id, score_date DESC
        )
        SELECT l.topic_id, l.composite_score, l.platform_count, l.score_date,
               p.score_prior,
               CASE WHEN p.score_prior IS NOT NULL AND p.score_prior > 0
                    THEN (l.composite_score - p.score_prior) / p.score_prior
                    ELSE NULL
               END AS change_pct
        FROM latest l
        LEFT JOIN LATERAL (
            SELECT ts.composite_score AS score_prior
            FROM topic_score ts
            WHERE ts.topic_id = l.topic_id
              AND ts.score_date <= l.score_date - INTERVAL '7 days'
            ORDER BY ts.score_date DESC
            LIMIT 1
        ) p ON TRUE
        """,
        [topic_ids],
    )
    score_map = {r["topic_id"]: r for r in scores}

    signal_aggs = _safe_query(
        """
        SELECT topic_id,
               MAX(snapshot_date) AS max_date,
               COUNT(DISTINCT source) FILTER (WHERE snapshot_date >= %s) AS active_sources,
               MIN(metric_value) FILTER (
                   WHERE source = 'kindle'
                     AND (metric_name = 'bsr' OR metric_name LIKE 'bsr_%%')
                     AND metric_name NOT LIKE '%%_cat_%%'
                     AND snapshot_date >= %s
               ) AS best_bsr
        FROM signal_snapshot
        WHERE topic_id = ANY(%s)
        GROUP BY topic_id
        """,
        [today - timedelta(days=14), today - timedelta(days=3), topic_ids],
    )
    bsr_map = {}
    updated_map = {}
    source_count_map = {}
    for r in signal_aggs:
        tid = r["topic_id"]
        if r.get("best_bsr") is not None:
            bsr_map[tid] = float(r["best_bsr"])
        if r.get("max_date"):
            updated_map[tid] = str(r["max_date"])
        source_count_map[tid] = int(r.get("active_sources") or 0)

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

    # The dashboard's "New Discoveries" section is intentionally limited to
    # book-level alerts that can deep-link into a concrete review workflow.
    discovery_alert_rows = _safe_query(
        """
        SELECT da.id, da.source, da.subject_title, da.subject_author,
               da.spike_metric, da.improvement, da.detected_date,
               da.topic_id, da.alert_type,
               da.source_ref->>'asin' AS asin,
               da.source_ref->'group_ids' AS group_ids,
               da.source_ref->>'book_title' AS book_title
        FROM discovery_alert da
        WHERE da.status = 'new'
          AND da.detected_date >= %s
          AND da.source IN ('kindle', 'tiktok_book')
        ORDER BY da.detected_date DESC, da.improvement DESC NULLS LAST
        LIMIT 10
        """,
        [dashboard_cutoff],
    )

    # Metric changes: compare latest snapshot vs latest snapshot at or before
    # week_ago. Uses two DISTINCT ON passes (same semantics as original) but
    # benefits from the new composite index on (topic_id, source, metric_name,
    # snapshot_date DESC).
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

    portfolio_signals = []
    for r in metric_changes:
        current = float(r["current_val"])
        prior = float(r["prior_val"])
        ratio = current / prior
        if ratio >= 5.0:
            signal_level = "Breakout signal"
        elif ratio >= 2.5:
            signal_level = "Early but rising"
        else:
            signal_level = "Worth watching"
        source_label = r["source"].replace("_", " ").title()
        portfolio_signals.append(
            {
                "topic_id": r["topic_id"],
                "display_name": r["display_name"],
                "headline": f"{r['display_name']} -- {source_label}: {prior:g} -> {current:g} ({ratio:.1f}x)",
                "source": r["source"],
                "signal_level": signal_level,
                "current_val": current,
                "prior_val": prior,
                "ratio": round(ratio, 1),
            }
        )
    portfolio_signals.sort(key=lambda s: s["ratio"], reverse=True)

    new_discoveries = []
    for a in discovery_alert_rows:
        imp_val = a.get("improvement")
        imp_f = float(imp_val) if imp_val else 0
        imp = f" (+{imp_f * 100:.0f}%)" if imp_val else ""
        if imp_f >= 2.0:
            signal_level = "Breakout signal"
        elif imp_f >= 0.5:
            signal_level = "Early but rising"
        else:
            signal_level = "New signal"
        new_discoveries.append(
            {
                "topic_id": a.get("topic_id"),
                "display_name": a["subject_title"],
                "headline": f"{a['subject_title']}{imp}",
                "source": a["source"],
                "signal_level": signal_level,
                "asin": a.get("asin"),
                "group_ids": a.get("group_ids"),
                "book_title": a.get("book_title"),
            }
        )

    def _load_findings(triage_status: str):
        statuses = ["new", "promoted"] if triage_status == "high" else ["new"]
        rows = _safe_query(
            """
            SELECT id, source, subject_title, subject_author,
                   corroboration_score, triage_status, triage_reasons,
                   improvement, detected_date, topic_id,
                   corroboration->'ai_digest'->>'summary' AS ai_digest,
                   corroboration->'web_intel'->>'buzz_summary' AS web_intel_summary,
                   triage_source_scores,
                   source_ref->>'asin' AS asin,
                   source_ref->'group_ids' AS group_ids,
                   source_ref->>'book_title' AS book_title
            FROM discovery_alert
            WHERE triage_status = %s
              AND detected_date >= %s
              AND status = ANY(%s)
            ORDER BY corroboration_score DESC NULLS LAST
            """,
            [triage_status, dashboard_cutoff, statuses],
        )
        findings = [dict(r) for r in rows]
        for finding in findings:
            if finding.get("detected_date"):
                finding["detected_date"] = str(finding["detected_date"])
            reasons = finding.get("triage_reasons")
            if isinstance(reasons, str):
                import json

                finding["triage_reasons"] = json.loads(reasons)
            source_scores = finding.get("triage_source_scores")
            if isinstance(source_scores, str):
                finding["triage_source_scores"] = _normalize_dict(source_scores)
        return findings

    agent_findings = _curate_dashboard_findings(_load_findings("high"), today=today)
    review_queue = _load_findings("medium")

    alert_count_rows = _safe_query(
        """
        SELECT triage_status, COUNT(*) AS cnt
        FROM discovery_alert
        WHERE detected_date >= %s
          AND (
              (
                triage_status = 'high'
                AND status IN ('new', 'promoted')
              )
              OR (
                triage_status = 'medium'
                AND status = 'new'
              )
          )
        GROUP BY triage_status
        """,
        [dashboard_cutoff],
    )
    alert_counts = {
        str(row["triage_status"]): int(row["cnt"]) for row in alert_count_rows
    }
    visible_high_alert_count = len(agent_findings)
    high_alert_count = alert_counts.get("high", 0)
    review_alert_count = alert_counts.get("medium", 0)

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
    if visible_high_alert_count:
        noun = "finding" if visible_high_alert_count == 1 else "findings"
        parts.append(f"{visible_high_alert_count} high-signal {noun}")
    elif review_alert_count:
        noun = "candidate" if review_alert_count == 1 else "candidates"
        parts.append(f"{review_alert_count} review {noun}")
    elif new_discoveries:
        discovery_count = len(new_discoveries)
        noun = "alert" if discovery_count == 1 else "alerts"
        parts.append(
            f"{discovery_count} new {noun} in the last {DASHBOARD_ALERT_WINDOW_DAYS} days"
        )
    summary_line = " / ".join(parts)

    return {
        "topics": enriched,
        "portfolio_signals": portfolio_signals,
        "new_discoveries": new_discoveries,
        "new_alert_count": len(new_discoveries),
        "agent_findings": agent_findings,
        "review_queue": review_queue,
        "high_alert_count": high_alert_count,
        "visible_high_alert_count": visible_high_alert_count,
        "review_alert_count": review_alert_count,
        "summary_line": summary_line,
    }


@router.get("/api/dashboard/summary")
def dashboard_summary():
    return _cached("dashboard_summary", _CACHE_TTL, _build_summary)


@router.post("/api/dashboard/findings/web-intel")
def refresh_dashboard_findings_web_intel(payload: DashboardWebIntelRefreshRequest):
    alert_ids = list(dict.fromkeys(payload.alert_ids))
    if not alert_ids:
        return {"items": []}

    rows = _safe_query(
        """
        SELECT id, source, subject_title, subject_author, corroboration
        FROM discovery_alert
        WHERE id = ANY(%s)
        ORDER BY id ASC
        """,
        [alert_ids],
    )

    items = []
    cache_changed = False
    for row in rows:
        alert_id = int(row["id"])
        source = str(row.get("source") or "")
        corroboration = _normalize_dict(row.get("corroboration"))
        existing_web_intel = _normalize_dict(corroboration.get("web_intel"))
        existing_summary = existing_web_intel.get("buzz_summary")

        if isinstance(existing_summary, str) and existing_summary.strip():
            items.append(
                {
                    "alert_id": alert_id,
                    "status": "cached",
                    "web_intel_summary": existing_summary.strip(),
                }
            )
            continue

        if source not in _WEB_INTEL_ELIGIBLE_SOURCES:
            items.append(
                {
                    "alert_id": alert_id,
                    "status": "skipped",
                    "web_intel_summary": None,
                }
            )
            continue

        title = str(row.get("subject_title") or "").strip()
        author = str(row.get("subject_author") or "").strip() or None
        if not title:
            items.append(
                {
                    "alert_id": alert_id,
                    "status": "skipped",
                    "web_intel_summary": None,
                }
            )
            continue

        web_intel = _fetch_web_intel(title, author) or {}
        summary = web_intel.get("buzz_summary")
        if isinstance(summary, str) and summary.strip():
            _persist_alert_web_intel(alert_id, web_intel)
            cache_changed = True
            items.append(
                {
                    "alert_id": alert_id,
                    "status": "ready",
                    "web_intel_summary": summary.strip(),
                }
            )
        else:
            items.append(
                {
                    "alert_id": alert_id,
                    "status": "empty",
                    "web_intel_summary": None,
                }
            )

    if cache_changed:
        _invalidate_dashboard_cache()

    return {"items": items}
