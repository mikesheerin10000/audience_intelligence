from __future__ import annotations

import json as _json
import os
from datetime import date, timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api.helpers import _safe_query

router = APIRouter()


@router.get("/api/source-health")
def source_health():
    today = date.today()
    yesterday = today - timedelta(days=1)
    sources = [
        "google_trends",
        "youtube",
        "reddit",
        "kindle",
        "tiktok",
        "instagram",
        "trade_press",
        "wikipedia",
        "ao3",
        "goodreads",
        "tumblr",
        "bluesky",
        "openlibrary",
        "tmdb",
        "google_books",
        "arctic_shift",
        "threads",
    ]
    stats = {}
    raw_sql: dict[str, str] = {
        "kindle": """
            SELECT
                COUNT(*) FILTER (WHERE kr.snapshot_date = %s) AS records_today,
                COUNT(*) FILTER (WHERE kr.snapshot_date = %s) AS records_yesterday,
                MAX(kr.captured_at) AS last_capture
            FROM kindle_ranking kr
            JOIN kindle_category kc ON kc.id = kr.category_id
            WHERE kc.tracked = TRUE AND kr.snapshot_date >= %s
        """,
        "tiktok": """
            SELECT
                COUNT(*) FILTER (WHERE d.snapshot_date = %s) AS records_today,
                COUNT(*) FILTER (WHERE d.snapshot_date = %s) AS records_yesterday,
                MAX(d.captured_at) AS last_capture
            FROM tiktok_hashtag_daily d
            JOIN tiktok_hashtag_group g ON g.id = d.group_id
            WHERE g.tracked = TRUE AND d.snapshot_date >= %s
        """,
        "instagram": """
            SELECT
                COUNT(*) FILTER (WHERE d.snapshot_date = %s) AS records_today,
                COUNT(*) FILTER (WHERE d.snapshot_date = %s) AS records_yesterday,
                MAX(d.captured_at) AS last_capture
            FROM instagram_hashtag_daily d
            JOIN instagram_hashtag_group g ON g.id = d.group_id
            WHERE g.tracked = TRUE AND d.snapshot_date >= %s
        """,
    }
    for source in sources:
        if source in raw_sql:
            rows = _safe_query(raw_sql[source], [today, yesterday, yesterday])
        else:
            rows = _safe_query(
                """
                SELECT
                    COUNT(*) FILTER (WHERE snapshot_date = %s) AS records_today,
                    COUNT(*) FILTER (WHERE snapshot_date = %s) AS records_yesterday,
                    MAX(captured_at) AS last_capture
                FROM signal_snapshot
                WHERE source = %s AND snapshot_date >= %s
                """,
                [today, yesterday, source, yesterday],
            )
        r = rows[0] if rows else {}
        stats[source] = {
            "records_today": r.get("records_today") or 0,
            "records_yesterday": r.get("records_yesterday") or 0,
            "last_capture": r.get("last_capture"),
        }

    gt = _safe_query(
        "SELECT COUNT(*) as cnt FROM google_trends_discovery WHERE discovery_date = %s",
        [today],
    )
    yt = _safe_query(
        "SELECT COUNT(*) as cnt FROM youtube_discovery WHERE discovery_date = %s",
        [today],
    )
    topic_counts = _safe_query(
        "SELECT status, COUNT(*) as cnt FROM topic GROUP BY status"
    )

    def _count(sql: str) -> int:
        rows = _safe_query(sql)
        return rows[0]["cnt"] if rows else 0

    coverage = {
        "gt_categories": _count(
            "SELECT COUNT(DISTINCT query_category) as cnt FROM google_trends_discovery"
        ),
        "yt_queries": _count(
            "SELECT COUNT(DISTINCT search_query) as cnt FROM youtube_discovery"
        ),
        "reddit_subs": _count(
            "SELECT COUNT(*) as cnt FROM reddit_community WHERE tracked = TRUE"
        ),
        "kindle_cats": _count(
            "SELECT COUNT(*) as cnt FROM kindle_category WHERE tracked = TRUE"
        ),
        "ig_groups": _count(
            "SELECT COUNT(*) as cnt FROM instagram_hashtag_group WHERE tracked = TRUE"
        ),
    }
    return {
        "source_stats": stats,
        "discovery_counts": {
            "google_trends": gt[0]["cnt"] if gt else 0,
            "youtube": yt[0]["cnt"] if yt else 0,
        },
        "topic_counts": {r["status"]: r["cnt"] for r in topic_counts}
        if topic_counts
        else {},
        "coverage": coverage,
    }


@router.get("/api/sources/health")
def source_health_compat():
    return source_health()


@router.get("/api/config/discovery")
def discovery_config():
    from config.categories import META_SUBREDDITS, TREND_CATEGORIES

    return {
        "trend_categories": TREND_CATEGORIES,
        "meta_subreddits": META_SUBREDDITS,
    }


@router.get("/api/system/api-keys")
def system_api_keys():
    keys = {
        "KEEPA_API_KEY": os.getenv("KEEPA_API_KEY"),
        "TUMBLR_API_KEY": os.getenv("TUMBLR_API_KEY"),
        "YOUTUBE_API_KEY": os.getenv("YOUTUBE_API_KEY"),
        "SERPAPI_KEY": os.getenv("SERPAPI_KEY"),
        "OPENROUTER_API_KEY": os.getenv("OPENROUTER_API_KEY"),
        "TMDB_API_KEY": os.getenv("TMDB_API_KEY"),
        "ENSEMBLEDATA_API_TOKEN": os.getenv("ENSEMBLEDATA_API_TOKEN"),
    }
    missing = [k for k, v in keys.items() if not v]
    return {"missing": missing}


@router.get("/api/config/scoring")
def scoring_config():
    from config.scoring_weights import BREADTH_MULTIPLIERS, SOURCE_WEIGHTS

    return {
        "source_weights": SOURCE_WEIGHTS,
        "breadth_multipliers": BREADTH_MULTIPLIERS,
    }


@router.get("/api/config/search-queries")
def search_queries():
    from config.categories import GENRE_SEARCH_QUERIES, TREND_CATEGORIES

    return {
        "trend_categories": TREND_CATEGORIES,
        "genre_search_queries": GENRE_SEARCH_QUERIES,
    }


@router.get("/api/source-config/coverage")
def source_config_coverage():
    ALL_SOURCES = [
        "wikipedia",
        "ao3",
        "goodreads",
        "tumblr",
        "youtube",
        "keepa",
        "kindle",
        "reddit",
        "google_trends",
        "bluesky",
        "openlibrary",
        "tmdb",
        "google_books",
        "arctic_shift",
        "threads",
    ]
    SOURCE_LABELS = {
        "wikipedia": "Wiki",
        "ao3": "AO3",
        "goodreads": "GR",
        "tumblr": "Tumblr",
        "youtube": "YT",
        "keepa": "Keepa",
        "kindle": "Kindle",
        "reddit": "Reddit",
        "google_trends": "GTrends",
        "bluesky": "Bsky",
        "openlibrary": "OLib",
        "tmdb": "TMDB",
        "google_books": "GBooks",
        "arctic_shift": "ArcShift",
        "threads": "Threads",
    }

    topics = _safe_query(
        "SELECT id, display_name, source_config FROM topic WHERE status = 'active' ORDER BY id"
    )
    snapshot_sources = _safe_query(
        """
        SELECT topic_id, source, COUNT(*) as cnt
        FROM signal_snapshot
        WHERE topic_id IN (SELECT id FROM topic WHERE status = 'active')
        GROUP BY topic_id, source
        """
    )
    has_data = {}
    for r in snapshot_sources:
        has_data.setdefault(r["topic_id"], set()).add(r["source"])

    kindle_linked = _safe_query(
        "SELECT DISTINCT topic_id FROM kindle_category WHERE topic_id IS NOT NULL"
    )
    kindle_topics = {r["topic_id"] for r in kindle_linked}

    reddit_linked = _safe_query(
        "SELECT DISTINCT topic_id FROM reddit_community WHERE topic_id IS NOT NULL"
    )
    reddit_topics = {r["topic_id"] for r in reddit_linked}

    rows = []
    for t in topics:
        tid = t["id"]
        sc = t.get("source_config") or {}
        if isinstance(sc, str):
            sc = _json.loads(sc)

        row = {"topic_id": tid, "topic": f"{t['display_name']} ({tid})", "sources": {}}
        for src in ALL_SOURCES:
            data_sources = has_data.get(tid, set())
            if src == "kindle":
                has = tid in kindle_topics or "kindle" in data_sources
                configured = tid in kindle_topics or "keepa" in sc
            elif src == "reddit":
                has = tid in reddit_topics or "reddit" in data_sources
                configured = tid in reddit_topics
            elif src == "google_trends":
                has = "google_trends" in data_sources
                configured = has
            else:
                has = src in data_sources
                configured = src in sc

            if has:
                status = "Data"
            elif configured:
                status = "Configured"
            else:
                status = "---"
            row["sources"][SOURCE_LABELS[src]] = status
        rows.append(row)
    return {"items": rows, "labels": list(SOURCE_LABELS.values())}


@router.get("/api/source-config/topics")
def source_config_topics():
    from scripts.sync_topic_config import load_yaml

    try:
        data = load_yaml()
    except FileNotFoundError:
        return {"items": []}
    items = []
    for slug, entry in data.items():
        items.append(
            {
                "slug": slug,
                "display_name": entry.get("display_name"),
                "topic_id": entry.get("topic_id"),
                "entry": entry,
            }
        )
    return {"items": items}


@router.get("/api/source-config/topic/{slug}")
def source_config_topic(slug: str):
    import yaml

    from scripts.sync_topic_config import load_yaml

    try:
        data = load_yaml()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="YAML file not found") from exc
    if slug not in data:
        raise HTTPException(status_code=404, detail="Topic not found")
    topic_yaml = yaml.dump(
        {slug: data[slug]},
        default_flow_style=False,
        allow_unicode=True,
        sort_keys=False,
        width=120,
    )
    return {"yaml_text": topic_yaml}


class SourceConfigUpdateRequest(BaseModel):
    yaml_text: str


@router.post("/api/source-config/topic")
def source_config_update(payload: SourceConfigUpdateRequest):
    import yaml

    from scripts.sync_topic_config import load_yaml, save_yaml, sync_single_topic

    parsed = yaml.safe_load(payload.yaml_text)
    if not isinstance(parsed, dict) or len(parsed) != 1:
        raise HTTPException(
            status_code=400, detail="YAML must contain exactly one top-level key"
        )

    try:
        data = load_yaml()
    except FileNotFoundError:
        data = {}
    new_slug = list(parsed.keys())[0]
    new_entry = parsed[new_slug]
    if "topic_id" not in new_entry or "display_name" not in new_entry:
        raise HTTPException(
            status_code=400, detail="Missing required fields: topic_id, display_name"
        )

    data[new_slug] = new_entry
    save_yaml(data)
    sync_single_topic(new_slug, new_entry)
    return {"ok": True, "slug": new_slug}


@router.post("/api/source-config/export")
def source_config_export():
    from scripts.sync_topic_config import YAML_PATH, export_from_db

    export_from_db()
    return {"ok": True, "path": str(YAML_PATH)}
