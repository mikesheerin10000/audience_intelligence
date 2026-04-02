from __future__ import annotations

import json
import threading
import time
from collections import OrderedDict
from datetime import date, timedelta

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from api.auth.dependencies import current_user_or_none, require_current_user
from api.helpers import _safe_query, _safe_transaction, _safe_write
from api.services.kindle_books import apply_kindle_alert_categories

router = APIRouter()
_DATE_TYPE = date

_cache: OrderedDict[str, tuple[float, object]] = OrderedDict()
_cache_lock = threading.Lock()
_CACHE_TTL = 30
_CACHE_MAX_KEYS = 256
DASHBOARD_ALERT_WINDOW_DAYS = 30
DASHBOARD_DISCOVERY_LIMIT = 5
DASHBOARD_DISCOVERY_QUERY_LIMIT = 25
DASHBOARD_TIKTOK_DISCOVERY_MAX_AGE_DAYS = 7
DASHBOARD_KINDLE_DISCOVERY_MAX_AGE_DAYS = 14
DASHBOARD_KINDLE_NOISE_MAX_AGE_DAYS = 3
_WEB_INTEL_ELIGIBLE_SOURCES = {"kindle", "tiktok_book"}
_WEB_INTEL_MAX_ALERT_IDS = 25
_AGENT_FINDINGS_MAX_ALERT_IDS = 50


class DashboardWebIntelRefreshRequest(BaseModel):
    alert_ids: list[int] = Field(
        default_factory=list, max_length=_WEB_INTEL_MAX_ALERT_IDS
    )


class AgentFindingSeenUpdate(BaseModel):
    alert_ids: list[int] = Field(
        default_factory=list, max_length=_AGENT_FINDINGS_MAX_ALERT_IDS
    )


class AgentFindingSeenUndoItem(BaseModel):
    alert_id: int
    topic_id: int
    previous_last_seen_alert_id: int | None = None
    previous_last_seen_detected_date: date | None = None


class AgentFindingSeenUndoRequest(BaseModel):
    items: list[AgentFindingSeenUndoItem] = Field(
        default_factory=list, max_length=_AGENT_FINDINGS_MAX_ALERT_IDS
    )


def _prune_cache(now: float, ttl: int) -> None:
    while _cache:
        oldest_key = next(iter(_cache))
        oldest_written_at = _cache[oldest_key][0]
        if now - oldest_written_at < ttl:
            break
        _cache.popitem(last=False)

    while len(_cache) >= _CACHE_MAX_KEYS:
        _cache.popitem(last=False)


def _cached(key: str, ttl: int, fn):
    now = time.monotonic()
    with _cache_lock:
        entry = _cache.get(key)
        if entry and now - entry[0] < ttl:
            return entry[1]
        _prune_cache(now, ttl)
    result = fn()
    write_now = time.monotonic()
    with _cache_lock:
        # Prune again because fn() may take long enough for entries to expire
        # while the dashboard query is in flight.
        _prune_cache(write_now, ttl)
        _cache.pop(key, None)
        _cache[key] = (write_now, result)
    return result


def _invalidate_dashboard_cache():
    with _cache_lock:
        stale_keys = [key for key in _cache if key.startswith("dashboard_summary")]
        for key in stale_keys:
            _cache.pop(key, None)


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


def _finding_detected_date(finding: dict[str, object]) -> date | None:
    value = finding.get("detected_date")
    if isinstance(value, _DATE_TYPE):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    isoformat = getattr(value, "isoformat", None)
    if callable(isoformat):
        try:
            return date.fromisoformat(str(isoformat())[:10])
        except ValueError:
            return None
    return None


def _normalized_group_ids(value: object) -> list[int]:
    items: list[object]
    if isinstance(value, list):
        items = value
    elif isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return []
        if not isinstance(parsed, list):
            return []
        items = parsed
    else:
        return []

    normalized: list[int] = []
    seen: set[int] = set()
    for item in items:
        try:
            group_id = int(item)
        except (TypeError, ValueError):
            continue
        if group_id <= 0 or group_id in seen:
            continue
        seen.add(group_id)
        normalized.append(group_id)
    return normalized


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


def _dashboard_discovery_priority(discovery: dict[str, object], today: date) -> float:
    improvement = max(float(discovery.get("improvement") or 0.0), 0.0)
    days_old = DASHBOARD_ALERT_WINDOW_DAYS
    detected_date = _finding_detected_date(discovery)
    if detected_date is not None:
        days_old = max((today - detected_date).days, 0)

    # Rank actionable discoveries primarily by spike strength, then let recency
    # and existing triage signal break ties without letting any single outlier
    # dominate the list.
    priority = min(improvement, 2.5) * 10.0
    priority += max(0, 10 - days_old)

    triage_status = str(discovery.get("triage_status") or "")
    if triage_status == "high":
        priority += 3.0
    elif triage_status == "medium":
        priority += 1.0
    elif triage_status == "noise":
        priority -= 20.0

    return round(priority, 1)


def _is_actionable_dashboard_discovery(
    discovery: dict[str, object], *, today: date
) -> bool:
    source = str(discovery.get("source") or "")
    detected_date = _finding_detected_date(discovery)
    if detected_date is None:
        return False

    days_old = max((today - detected_date).days, 0)
    if source == "kindle":
        if not discovery.get("asin"):
            return False
        triage_status = str(discovery.get("triage_status") or "")
        if triage_status == "noise":
            return days_old <= DASHBOARD_KINDLE_NOISE_MAX_AGE_DAYS
        return days_old <= DASHBOARD_KINDLE_DISCOVERY_MAX_AGE_DAYS

    if source != "tiktok_book":
        return False

    title = discovery.get("book_title") or discovery.get("subject_title")
    if not isinstance(title, str) or not title.strip():
        return False
    if not _normalized_group_ids(discovery.get("group_ids")):
        return False

    return days_old <= DASHBOARD_TIKTOK_DISCOVERY_MAX_AGE_DAYS


def _curate_dashboard_discoveries(
    discoveries: list[dict[str, object]], *, today: date
) -> list[dict[str, object]]:
    ranked = sorted(
        (
            discovery
            for discovery in discoveries
            if _is_actionable_dashboard_discovery(discovery, today=today)
        ),
        key=lambda discovery: (
            -_dashboard_discovery_priority(discovery, today),
            -(_finding_detected_date(discovery) or date.min).toordinal(),
            -max(float(discovery.get("improvement") or 0.0), 0.0),
            _normalized_finding_text(
                discovery.get("book_title") or discovery.get("subject_title")
            ),
            str(discovery.get("source") or ""),
            -int(discovery.get("id") or 0),
        ),
    )

    curated: list[dict[str, object]] = []
    seen_keys: set[tuple[str, str]] = set()
    for discovery in ranked:
        key = _finding_book_key(discovery)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        curated.append(discovery)
        if len(curated) >= DASHBOARD_DISCOVERY_LIMIT:
            break
    return curated


def _curate_dashboard_findings(
    findings: list[dict[str, object]], *, today: date
) -> list[dict[str, object]]:
    ranked = [
        (
            _dashboard_priority(finding, today),
            finding,
        )
        for finding in findings
    ]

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
    return deduped


def _dedupe_review_queue(findings: list[dict[str, object]]) -> list[dict[str, object]]:
    preferred_kindle_rows: dict[str, dict[str, object]] = {}
    for finding in findings:
        if finding.get("source") != "kindle":
            continue

        asin = str(finding.get("asin") or "").strip()
        if not asin:
            continue

        preferred = preferred_kindle_rows.get(asin)
        if preferred is None:
            preferred_kindle_rows[asin] = finding
            continue

        finding_key = (
            _finding_detected_date(finding) or date.min,
            int(finding.get("id") or 0),
        )
        preferred_key = (
            _finding_detected_date(preferred) or date.min,
            int(preferred.get("id") or 0),
        )
        if finding_key > preferred_key:
            preferred_kindle_rows[asin] = finding

    deduped: list[dict[str, object]] = []
    seen_kindle_asins: set[str] = set()
    for finding in findings:
        if finding.get("source") != "kindle":
            deduped.append(finding)
            continue

        asin = str(finding.get("asin") or "").strip()
        if not asin:
            deduped.append(finding)
            continue
        if preferred_kindle_rows.get(asin) is not finding:
            continue
        if asin in seen_kindle_asins:
            continue

        seen_kindle_asins.add(asin)
        deduped.append(finding)
    return deduped


def _load_seen_agent_findings(
    findings: list[dict[str, object]], *, user_id: int | None
) -> dict[int, tuple[date | None, int]]:
    if user_id is None:
        return {}

    topic_ids = sorted(
        {
            int(topic_id)
            for topic_id in (finding.get("topic_id") for finding in findings)
            if isinstance(topic_id, int)
        }
    )
    if not topic_ids:
        return {}

    rows = _safe_query(
        """
        SELECT topic_id, last_seen_alert_id, last_seen_detected_date
        FROM agent_finding_seen_state
        WHERE topic_id = ANY(%s)
          AND user_id = %s
        """,
        [topic_ids, user_id],
    )
    return {
        int(row["topic_id"]): (
            row.get("last_seen_detected_date"),
            int(row.get("last_seen_alert_id") or 0),
        )
        for row in rows
    }


def _finding_is_newer_than_seen(
    finding: dict[str, object], seen_state: tuple[date | None, int] | None
) -> bool:
    if seen_state is None:
        return True

    seen_date, seen_alert_id = seen_state
    detected_date = _finding_detected_date(finding)
    finding_id = int(finding.get("id") or 0)
    if detected_date is None or seen_date is None:
        return finding_id > seen_alert_id
    if detected_date > seen_date:
        return True
    if detected_date < seen_date:
        return False
    return finding_id > seen_alert_id


def _filter_seen_agent_findings(
    findings: list[dict[str, object]], *, user_id: int | None
) -> list[dict[str, object]]:
    seen_by_topic = _load_seen_agent_findings(findings, user_id=user_id)
    if not seen_by_topic:
        return findings
    return [
        finding
        for finding in findings
        if _finding_is_newer_than_seen(
            finding,
            seen_by_topic.get(
                int(finding["topic_id"])
                if isinstance(finding.get("topic_id"), int)
                else -1
            ),
        )
    ]


def _load_seen_alert_rows(alert_ids: list[int]) -> list[dict[str, object]]:
    deduped_ids = list(dict.fromkeys(alert_ids))
    if not deduped_ids:
        return []
    rows = _safe_query(
        """
        SELECT id, topic_id, detected_date
        FROM discovery_alert
        WHERE id = ANY(%s)
        ORDER BY id ASC
        """,
        [deduped_ids],
    )
    return [dict(row) for row in rows if row.get("topic_id")]


def _load_latest_promoted_alert_rows(
    topic_ids: list[int], *, cutoff: date
) -> dict[int, dict[str, object]]:
    if not topic_ids:
        return {}
    rows = _safe_query(
        """
        SELECT id, topic_id, detected_date
        FROM discovery_alert
        WHERE topic_id = ANY(%s)
          AND triage_status = 'high'
          AND status = 'promoted'
          AND detected_date >= %s
        ORDER BY topic_id ASC, detected_date DESC, id DESC
        """,
        [topic_ids, cutoff],
    )
    latest_by_topic: dict[int, dict[str, object]] = {}
    for row in rows:
        topic_id = int(row["topic_id"])
        if topic_id not in latest_by_topic:
            latest_by_topic[topic_id] = dict(row)
    return latest_by_topic


def _load_seen_state(
    topic_ids: list[int], *, user_id: int
) -> dict[int, tuple[int | None, date | None]]:
    if not topic_ids:
        return {}
    rows = _safe_query(
        """
        SELECT topic_id, last_seen_alert_id, last_seen_detected_date
        FROM agent_finding_seen_state
        WHERE topic_id = ANY(%s)
          AND user_id = %s
        """,
        [topic_ids, user_id],
    )
    return {
        int(row["topic_id"]): (
            int(row["last_seen_alert_id"])
            if row.get("last_seen_alert_id") is not None
            else None,
            row.get("last_seen_detected_date"),
        )
        for row in rows
    }


def _build_summary(*, user_id: int | None = None):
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
               da.triage_status,
               da.topic_id, da.alert_type,
               da.source_ref->>'asin' AS asin,
               da.source_ref->>'book_id' AS book_id,
               da.source_ref->'group_ids' AS group_ids,
               da.source_ref->>'book_title' AS book_title,
               COALESCE(NULLIF(da.details->>'category_name', ''), da.details->>'tracking_category') AS category
        FROM discovery_alert da
        WHERE da.status = 'new'
          AND da.detected_date >= %s
          AND da.source IN ('kindle', 'tiktok_book')
        ORDER BY da.detected_date DESC, da.improvement DESC NULLS LAST
        LIMIT %s
        """,
        [dashboard_cutoff, DASHBOARD_DISCOVERY_QUERY_LIMIT],
    )
    discovery_alert_rows = apply_kindle_alert_categories(
        [dict(row) for row in discovery_alert_rows]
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
    for a in _curate_dashboard_discoveries(
        [dict(row) for row in discovery_alert_rows], today=today
    ):
        imp_val = a.get("improvement")
        imp_f = float(imp_val) if imp_val else 0
        imp = f" (+{imp_f * 100:.0f}%)" if imp_val else ""
        if imp_f >= 2.0:
            signal_level = "Breakout signal"
        elif imp_f >= 0.5:
            signal_level = "Early but rising"
        else:
            signal_level = "New signal"
        discovery = {
            "topic_id": a.get("topic_id"),
            "display_name": a["subject_title"],
            "headline": f"{a['subject_title']}{imp}",
            "source": a["source"],
            "signal_level": signal_level,
            "asin": a.get("asin"),
            "group_ids": _normalized_group_ids(a.get("group_ids")) or None,
            "book_title": a.get("book_title"),
        }
        if a.get("category"):
            discovery["category"] = a.get("category")
        new_discoveries.append(discovery)

    def _load_findings(*, triage_statuses: list[str], statuses: list[str]):
        rows = _safe_query(
            """
            SELECT id, source, subject_title, subject_author,
                   corroboration_score, triage_status, triage_reasons, status,
                   improvement, detected_date, topic_id,
                   corroboration->'ai_digest'->>'summary' AS ai_digest,
                   corroboration->'web_intel'->>'buzz_summary' AS web_intel_summary,
                   triage_source_scores,
                   source_ref->>'asin' AS asin,
                   source_ref->>'book_id' AS book_id,
                   source_ref->'group_ids' AS group_ids,
                   source_ref->>'book_title' AS book_title,
                   COALESCE(NULLIF(details->>'category_name', ''), details->>'tracking_category') AS category
            FROM discovery_alert
            WHERE triage_status = ANY(%s)
              AND detected_date >= %s
              AND status = ANY(%s)
            ORDER BY corroboration_score DESC NULLS LAST
            """,
            [triage_statuses, dashboard_cutoff, statuses],
        )
        findings = apply_kindle_alert_categories([dict(r) for r in rows])
        for finding in findings:
            if finding.get("detected_date"):
                finding["detected_date"] = str(finding["detected_date"])
            if not finding.get("category"):
                finding.pop("category", None)
            reasons = finding.get("triage_reasons")
            if isinstance(reasons, str):
                import json

                finding["triage_reasons"] = json.loads(reasons)
            source_scores = finding.get("triage_source_scores")
            if isinstance(source_scores, str):
                finding["triage_source_scores"] = _normalize_dict(source_scores)
        return findings

    promoted_findings = _load_findings(triage_statuses=["high"], statuses=["promoted"])
    agent_findings = _curate_dashboard_findings(
        _filter_seen_agent_findings(promoted_findings, user_id=user_id),
        today=today,
    )
    review_queue = _dedupe_review_queue(
        _load_findings(triage_statuses=["high", "medium"], statuses=["new"])
    )

    alert_count_rows = _safe_query(
        """
        SELECT triage_status, status, COUNT(*) AS cnt
        FROM discovery_alert
        WHERE detected_date >= %s
          AND (
              (
                triage_status = 'high'
                AND status = 'promoted'
              )
              OR (
                triage_status IN ('high', 'medium')
                AND status = 'new'
              )
          )
        GROUP BY triage_status, status
        """,
        [dashboard_cutoff],
    )
    promoted_high_alert_count = 0
    review_alert_count = 0
    for row in alert_count_rows:
        triage_status = str(row["triage_status"])
        status = str(row["status"])
        count = int(row["cnt"])
        if triage_status == "high" and status == "promoted":
            promoted_high_alert_count += count
    review_alert_count = len(review_queue)
    visible_high_alert_count = len(agent_findings)
    high_alert_count = promoted_high_alert_count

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
def dashboard_summary(request: Request):
    current_user = current_user_or_none(request)
    user_id = (
        int(current_user["id"]) if current_user and current_user.get("id") else None
    )
    cache_key = (
        f"dashboard_summary:{user_id}" if user_id is not None else "dashboard_summary"
    )
    return _cached(cache_key, _CACHE_TTL, lambda: _build_summary(user_id=user_id))


@router.post("/api/dashboard/agent-findings/mark-seen")
def mark_agent_findings_seen(payload: AgentFindingSeenUpdate, request: Request):
    current_user = require_current_user(request)
    rows = _load_seen_alert_rows(payload.alert_ids)
    latest_by_topic: dict[int, dict[str, object]] = {}
    for row in rows:
        topic_id = int(row["topic_id"])
        existing = latest_by_topic.get(topic_id)
        detected_date = row.get("detected_date")
        candidate = (
            detected_date or date.min,
            int(row.get("id") or 0),
        )
        existing_key = (
            (existing.get("detected_date") or date.min) if existing else date.min,
            int(existing.get("id") or 0) if existing else 0,
        )
        if existing is None or candidate > existing_key:
            latest_by_topic[topic_id] = row

    dashboard_cutoff = date.today() - timedelta(days=DASHBOARD_ALERT_WINDOW_DAYS)
    latest_promoted_by_topic = _load_latest_promoted_alert_rows(
        sorted(latest_by_topic.keys()),
        cutoff=dashboard_cutoff,
    )
    for topic_id, row in latest_promoted_by_topic.items():
        latest_by_topic[topic_id] = row

    prior_seen_state = _load_seen_state(
        sorted(latest_by_topic.keys()),
        user_id=int(current_user["id"]),
    )

    writes: list[tuple[str, list | None]] = []
    for topic_id, row in latest_by_topic.items():
        writes.append(
            (
                """
                INSERT INTO agent_finding_seen_state
                (user_id, topic_id, last_seen_alert_id, last_seen_detected_date)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (user_id, topic_id) DO UPDATE
                SET last_seen_alert_id = EXCLUDED.last_seen_alert_id,
                    last_seen_detected_date = EXCLUDED.last_seen_detected_date,
                    updated_at = NOW()
                """,
                [
                    int(current_user["id"]),
                    topic_id,
                    int(row["id"]),
                    row.get("detected_date"),
                ],
            )
        )
    if writes:
        _safe_transaction(writes)
        _invalidate_dashboard_cache()

    items = []
    for topic_id, row in sorted(latest_by_topic.items()):
        previous_alert_id, previous_detected_date = prior_seen_state.get(
            topic_id, (None, None)
        )
        items.append(
            {
                "alert_id": int(row["id"]),
                "topic_id": topic_id,
                "previous_last_seen_alert_id": previous_alert_id,
                "previous_last_seen_detected_date": (
                    str(previous_detected_date) if previous_detected_date else None
                ),
            }
        )
    return {"ok": True, "items": items}


@router.post("/api/dashboard/agent-findings/undo-seen")
def undo_agent_findings_seen(payload: AgentFindingSeenUndoRequest, request: Request):
    current_user = require_current_user(request)
    latest_by_topic: dict[int, AgentFindingSeenUndoItem] = {}
    for item in payload.items:
        latest_by_topic[item.topic_id] = item
    if latest_by_topic:
        current_seen_state = _load_seen_state(
            sorted(latest_by_topic.keys()),
            user_id=int(current_user["id"]),
        )
        stale_topic_ids = [
            topic_id
            for topic_id, item in latest_by_topic.items()
            if current_seen_state.get(topic_id, (None, None))[0] != item.alert_id
        ]
        if stale_topic_ids:
            raise HTTPException(
                status_code=409,
                detail="Seen state changed. Refresh and try again.",
            )
        writes: list[tuple[str, list | None]] = []
        for topic_id, item in sorted(latest_by_topic.items()):
            if item.previous_last_seen_alert_id is None:
                writes.append(
                    (
                        "DELETE FROM agent_finding_seen_state WHERE user_id = %s AND topic_id = %s",
                        [int(current_user["id"]), topic_id],
                    )
                )
                continue
            writes.append(
                (
                    """
                    INSERT INTO agent_finding_seen_state
                    (user_id, topic_id, last_seen_alert_id, last_seen_detected_date)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (user_id, topic_id) DO UPDATE
                    SET last_seen_alert_id = EXCLUDED.last_seen_alert_id,
                        last_seen_detected_date = EXCLUDED.last_seen_detected_date,
                        updated_at = NOW()
                    """,
                    [
                        int(current_user["id"]),
                        topic_id,
                        item.previous_last_seen_alert_id,
                        item.previous_last_seen_detected_date,
                    ],
                )
            )
        _safe_transaction(writes)
        _invalidate_dashboard_cache()
    return {"ok": True}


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
