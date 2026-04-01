from __future__ import annotations

import argparse
import json
from datetime import date

from db.connection import execute_query

CONFIG_TO_SNAPSHOT_SOURCES = {
    "keepa": {"kindle"},
    "kindle": {"kindle"},
    "goodreads": {"goodreads"},
    "google_trends": {"google_trends"},
    "reddit": {"reddit"},
    "wikipedia": {"wikipedia"},
    "tiktok": {"tiktok"},
    "instagram": {"instagram"},
    "threads": {"threads"},
    "bluesky": {"bluesky"},
    "tumblr": {"tumblr"},
    "ao3": {"ao3"},
    "openlibrary": {"openlibrary"},
    "google_books": {"google_books"},
    "tmdb": {"tmdb"},
    "amazon_reviews": {"kindle"},
}

AI_BRIEF_SOURCE_PATTERNS = {
    "google_trends": ("google trends", "search interest"),
    "serpapi_news": ("google news", "news coverage"),
    "serpapi_organic": ("google search", "search results"),
    "reddit": ("reddit",),
    "wikipedia": ("wikipedia",),
    "kindle": ("kindle",),
    "goodreads": ("goodreads",),
    "tiktok": ("tiktok",),
    "instagram": ("instagram",),
    "threads": ("threads",),
    "bluesky": ("bluesky",),
}


def _parse_json(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _normalize_list(value) -> list[object]:
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def _normalize_group_ids(value) -> list[int]:
    normalized: list[int] = []
    seen: set[int] = set()
    for item in _normalize_list(value):
        try:
            group_id = int(item)
        except (TypeError, ValueError):
            continue
        if group_id <= 0 or group_id in seen:
            continue
        seen.add(group_id)
        normalized.append(group_id)
    return normalized


def _normalize_snapshot_sources(value) -> set[str]:
    if isinstance(value, dict):
        return {str(key) for key, count in value.items() if int(count or 0) > 0}
    return {str(item) for item in _normalize_list(value) if str(item)}


def _has_meaningful_value(value) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return True
    if isinstance(value, list):
        return any(_has_meaningful_value(item) for item in value)
    if isinstance(value, dict):
        return any(_has_meaningful_value(item) for item in value.values())
    return False


def _visible_corroboration_sources(corroboration) -> set[str]:
    payload = _parse_json(corroboration)
    visible: set[str] = set()
    for source, value in payload.items():
        if source in {"ai_digest", "web_intel", "summary"}:
            continue
        if source == "google_trends" and isinstance(value, dict):
            if float(value.get("recent_avg") or 0.0) <= 0:
                continue
        if _has_meaningful_value(value):
            visible.add(source)
    return visible


def _mentioned_ai_brief_sources(summary: str) -> set[str]:
    normalized = " ".join(summary.lower().split())
    mentioned = set()
    for source, patterns in AI_BRIEF_SOURCE_PATTERNS.items():
        if any(pattern in normalized for pattern in patterns):
            mentioned.add(source)
    return mentioned


def _normalize_date(value) -> str | None:
    if isinstance(value, str):
        return value[:10]
    isoformat = getattr(value, "isoformat", None)
    if callable(isoformat):
        return str(isoformat())[:10]
    return None


def find_ai_brief_conflicts() -> list[dict[str, object]]:
    rows = execute_query(
        """
        /* audit_ai_brief_conflicts */
        SELECT id AS alert_id,
               subject_title,
               subject_author,
               corroboration
        FROM discovery_alert
        WHERE status = 'promoted'
          AND detected_date >= CURRENT_DATE - INTERVAL '180 days'
        ORDER BY detected_date DESC, id DESC
        """
    )

    issues: list[dict[str, object]] = []
    for row in rows:
        if row.get("missing_sources") is not None:
            missing_sources = sorted(str(source) for source in _normalize_list(row.get("missing_sources")))
        else:
            corroboration = _parse_json(row.get("corroboration"))
            ai_digest = _parse_json(corroboration.get("ai_digest"))
            summary = ai_digest.get("summary")
            if not isinstance(summary, str) or not summary.strip():
                continue
            mentioned_sources = _mentioned_ai_brief_sources(summary)
            visible_sources = _visible_corroboration_sources(corroboration)
            missing_sources = sorted(mentioned_sources - visible_sources)
        if not missing_sources:
            continue
        issues.append(
            {
                "alert_id": int(row["alert_id"]),
                "subject_title": str(row["subject_title"]),
                "subject_author": row.get("subject_author"),
                "missing_sources": missing_sources,
            }
        )
    return issues


def find_dead_source_topics() -> list[dict[str, object]]:
    rows = execute_query(
        """
        /* audit_dead_source_topics */
        SELECT t.id AS topic_id,
               t.display_name,
               t.source_config,
               COALESCE(
                   JSONB_OBJECT_AGG(ss.source, ss.source_count)
                   FILTER (WHERE ss.source IS NOT NULL),
                   '{}'::jsonb
               ) AS snapshot_sources
        FROM topic t
        LEFT JOIN (
            SELECT topic_id, source, COUNT(*) AS source_count
            FROM signal_snapshot
            GROUP BY topic_id, source
        ) ss ON ss.topic_id = t.id
        WHERE t.status IN ('active', 'watching', 'archived')
        GROUP BY t.id, t.display_name, t.source_config
        ORDER BY t.id
        """
    )

    issues: list[dict[str, object]] = []
    for row in rows:
        if row.get("dead_sources") is not None:
            dead_sources = sorted(str(source) for source in _normalize_list(row.get("dead_sources")))
        else:
            source_config = _parse_json(row.get("source_config"))
            snapshot_sources = _normalize_snapshot_sources(row.get("snapshot_sources"))
            dead_sources = []
            for config_source, config_value in source_config.items():
                if not _has_meaningful_value(config_value):
                    continue
                expected_sources = CONFIG_TO_SNAPSHOT_SOURCES.get(
                    config_source, {str(config_source)}
                )
                if snapshot_sources.isdisjoint(expected_sources):
                    dead_sources.append(str(config_source))
            dead_sources.sort()
        if not dead_sources:
            continue
        issues.append(
            {
                "topic_id": int(row["topic_id"]),
                "display_name": str(row["display_name"]),
                "dead_sources": dead_sources,
            }
        )
    return issues


def find_stale_discovery_targets(today: date | None = None) -> list[dict[str, object]]:
    today = today or date.today()
    rows = execute_query(
        """
        /* audit_stale_discovery_targets */
        SELECT id AS alert_id,
               source,
               subject_title,
               detected_date,
               source_ref
        FROM discovery_alert
        WHERE status = 'new'
          AND source IN ('kindle', 'tiktok_book')
          AND detected_date >= CURRENT_DATE - INTERVAL '60 days'
        ORDER BY detected_date DESC, id DESC
        """
    )

    issues: list[dict[str, object]] = []
    for row in rows:
        if row.get("reason") is not None:
            reason = str(row["reason"])
        else:
            source = str(row.get("source") or "")
            source_ref = _parse_json(row.get("source_ref"))
            if source == "kindle":
                reason = "missing_asin" if not source_ref.get("asin") else ""
            elif source == "tiktok_book":
                group_ids = _normalize_group_ids(source_ref.get("group_ids"))
                book_title = source_ref.get("book_title") or row.get("subject_title")
                detected_text = _normalize_date(row.get("detected_date"))
                detected = date.fromisoformat(detected_text) if detected_text else None
                if not book_title or not group_ids:
                    reason = "missing_current_review_target"
                elif detected is not None and (today - detected).days > 7:
                    reason = "stale_tiktok_discovery"
                else:
                    reason = ""
            else:
                reason = ""
        if not reason:
            continue
        issues.append(
            {
                "alert_id": int(row["alert_id"]),
                "source": str(row["source"]),
                "subject_title": str(row["subject_title"]),
                "detected_date": _normalize_date(row.get("detected_date")),
                "reason": reason,
            }
        )
    return issues


def find_missing_goodreads_history() -> list[dict[str, object]]:
    rows = execute_query(
        """
        /* audit_missing_goodreads_history */
        SELECT t.id AS topic_id,
               t.display_name,
               t.source_config->'goodreads'->>'book_id' AS goodreads_book_id,
               COUNT(DISTINCT DATE_TRUNC('month', ss.snapshot_date)) AS history_months
        FROM topic t
        LEFT JOIN signal_snapshot ss
          ON ss.topic_id = t.id
         AND ss.source = 'goodreads'
         AND ss.metric_name = 'new_reviews_sampled'
        WHERE t.status IN ('active', 'watching')
          AND t.source_config ? 'goodreads'
        GROUP BY t.id, t.display_name, t.source_config
        HAVING COUNT(DISTINCT DATE_TRUNC('month', ss.snapshot_date)) < 2
        ORDER BY history_months ASC, t.id ASC
        """
    )

    issues: list[dict[str, object]] = []
    for row in rows:
        goodreads_book_id = row.get("goodreads_book_id")
        if not goodreads_book_id:
            continue
        issues.append(
            {
                "topic_id": int(row["topic_id"]),
                "display_name": str(row["display_name"]),
                "goodreads_book_id": str(goodreads_book_id),
                "history_months": int(row.get("history_months") or 0),
            }
        )
    return issues


def build_audit_report(today: date | None = None) -> dict[str, object]:
    today = today or date.today()
    report = {
        "generated_at": today.isoformat(),
        "counts": {},
        "ai_brief_conflicts": find_ai_brief_conflicts(),
        "dead_source_topics": find_dead_source_topics(),
        "stale_discovery_targets": find_stale_discovery_targets(today=today),
        "missing_goodreads_history": find_missing_goodreads_history(),
    }
    report["counts"] = {
        "ai_brief_conflicts": len(report["ai_brief_conflicts"]),
        "dead_source_topics": len(report["dead_source_topics"]),
        "stale_discovery_targets": len(report["stale_discovery_targets"]),
        "missing_goodreads_history": len(report["missing_goodreads_history"]),
    }
    return report


def print_report(report: dict[str, object]) -> None:
    print(json.dumps(report, indent=2, sort_keys=False))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit demo data for AI Brief, source-config, and deep-link drift.",
    )
    parser.parse_args(argv)
    print_report(build_audit_report())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
