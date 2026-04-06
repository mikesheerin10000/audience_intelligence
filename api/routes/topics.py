from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from api.helpers import (
    PYTHON,
    WatchlistStateRequest,
    _safe_query,
    _safe_transaction,
    _safe_write,
    escape_like,
)
from api.jobs import start_job
from api.routes.tiktok.keywords import topic_keyword_top_posts_by_date
from engine.corroboration import build_display_ai_digest
from engine.topic_corroboration import (
    TRACKED_CORROBORATION_SOURCES,
    build_current_topic_corroboration,
)
from scripts.prune_topic_sources import live_source_config, normalized_snapshot_sources

logger = logging.getLogger(__name__)

router = APIRouter()
_TIKTOK_KEYWORD_METRICS = ("posts_per_day", "avg_views", "unique_creators")


class CreateTopicRequest(BaseModel):
    title: str
    category: Optional[str] = None


def _topic_primary_asin(source_config: object) -> str | None:
    if not isinstance(source_config, dict):
        return None

    keepa = source_config.get("keepa")
    if not isinstance(keepa, dict):
        return None

    asins = keepa.get("asins")
    if isinstance(asins, list):
        for candidate in asins:
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
        return None

    if isinstance(asins, dict):
        # source_config is stored as JSONB, so object key order is not a stable
        # proxy for "first configured". Until we persist an explicit primary ASIN,
        # canonicalize to the lexicographically smallest non-empty key.
        candidates = sorted(
            key.strip() for key in asins.keys() if isinstance(key, str) and key.strip()
        )
        return candidates[0] if candidates else None

    return None


def _topic_book_note(primary_asin: str | None) -> dict[str, object | None]:
    if not primary_asin:
        return {
            "primary_asin": None,
            "book_note": None,
            "book_note_updated_at": None,
        }

    # This helper only runs on the single-topic detail endpoint. If we ever need
    # book note hydration in list endpoints, fold this into the main query to
    # avoid per-row lookups.
    rows = _safe_query(
        """
        SELECT note, note_updated_at
        FROM kindle_book
        WHERE asin = %s
        """,
        [primary_asin],
    )
    row = rows[0] if rows else {}
    return {
        "primary_asin": primary_asin,
        "book_note": row.get("note"),
        "book_note_updated_at": row.get("note_updated_at"),
    }


def _topic_snapshot_sources(topic_id: int) -> set[str]:
    rows = _safe_query(
        """
        SELECT source, COUNT(*) AS source_count
        FROM signal_snapshot
        WHERE topic_id = %s
        GROUP BY source
        """,
        [topic_id],
    )
    return normalized_snapshot_sources(
        {row["source"]: row["source_count"] for row in rows}
    )


def _topic_web_intel(topic_id: int) -> dict[str, object | None]:
    rows = _safe_query(
        """
        SELECT id AS web_intel_alert_id,
               corroboration,
               corroboration->'web_intel'->>'buzz_summary' AS web_intel_summary
        FROM discovery_alert
        WHERE topic_id = %s
          AND source IN ('kindle', 'tiktok_book')
        ORDER BY CASE
                   WHEN corroboration->'web_intel'->>'buzz_summary' IS NOT NULL THEN 0
                   ELSE 1
                 END,
                 detected_date DESC,
                 id DESC
        LIMIT 1
        """,
        [topic_id],
    )
    row = rows[0] if rows else {}
    corroboration = row.get("corroboration")
    return {
        "web_intel_alert_id": row.get("web_intel_alert_id"),
        "ai_digest": build_display_ai_digest("", "", corroboration),
        "ai_corroboration": corroboration if isinstance(corroboration, dict) else None,
        "web_intel_summary": row.get("web_intel_summary"),
    }


def _topic_current_corroboration(topic_id: int) -> dict[str, object | None]:
    rows = _safe_query(
        """
        SELECT DISTINCT ON (source, metric_name)
               source,
               metric_name,
               metric_value,
               metadata,
               snapshot_date,
               captured_at
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = ANY(%s)
        ORDER BY source, metric_name, snapshot_date DESC, captured_at DESC
        """,
        [topic_id, list(TRACKED_CORROBORATION_SOURCES)],
    )
    return build_current_topic_corroboration(rows)


def _tiktok_keyword_metric_rows(
    topic_id: int,
    start_date: date | None = None,
    latest_only: bool = False,
) -> list[dict]:
    clauses = ["topic_id = %s"]
    params: list[object] = [topic_id]
    if start_date is not None:
        clauses.append("snapshot_date >= %s")
        params.append(start_date)

    rows = _safe_query(
        f"""
        SELECT snapshot_date,
               ARRAY_AGG(DISTINCT keyword ORDER BY keyword) AS keywords,
               SUM(post_count)::real AS post_count,
               CASE WHEN SUM(post_count) > 0
                    THEN SUM(total_views)::real / SUM(post_count)
                    ELSE 0 END AS avg_views,
               SUM(unique_creators)::real AS unique_creators
        FROM tiktok_keyword_daily
        WHERE {" AND ".join(clauses)}
        GROUP BY snapshot_date
        ORDER BY snapshot_date {"DESC" if latest_only else "ASC"}
        """,
        params,
    )
    if latest_only:
        rows = sorted(rows, key=lambda row: row.get("snapshot_date"), reverse=True)[:1]
    if not rows:
        return []

    filtered_posts_by_date = topic_keyword_top_posts_by_date(
        topic_id, query_fn=_safe_query
    )

    results: list[dict] = []
    for row in rows:
        metadata = {
            "keywords": list(row.get("keywords") or []),
            "source_api": "ensembledata_keyword_search",
        }
        for metric_name, column in [
            ("posts_per_day", "post_count"),
            ("avg_views", "avg_views"),
            ("unique_creators", "unique_creators"),
        ]:
            value = row.get(column)
            if value is None:
                continue
            if (
                metric_name == "posts_per_day"
                and float(value) > 0
                and not filtered_posts_by_date.get(str(row["snapshot_date"]))
            ):
                value = 0
            results.append(
                {
                    "source": "tiktok",
                    "metric_name": metric_name,
                    "snapshot_date": row["snapshot_date"],
                    "metric_value": float(value),
                    "metadata": metadata,
                }
            )
    return results


def _overlay_tiktok_keyword_metrics(
    rows: list[dict],
    topic_id: int,
    start_date: date | None = None,
    latest_only: bool = False,
) -> list[dict]:
    keyword_rows = _tiktok_keyword_metric_rows(
        topic_id,
        start_date=start_date,
        latest_only=latest_only,
    )
    if not keyword_rows:
        return rows

    filtered = [
        row
        for row in rows
        if row.get("source") != "tiktok"
        or row.get("metric_name") not in _TIKTOK_KEYWORD_METRICS
    ]
    filtered.extend(keyword_rows)
    return filtered


@router.get("/api/topics")
def list_topics(
    status: Optional[str] = Query("active"),
    q: Optional[str] = Query(None),
    limit: int = Query(200, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    where = []
    params = []
    if status:
        where.append("t.status = %s")
        params.append(status)
    if q:
        escaped_q = escape_like(q)
        where.append(
            "(t.display_name ILIKE %s ESCAPE '\\' OR t.slug ILIKE %s ESCAPE '\\')"
        )
        params.extend([f"%{escaped_q}%", f"%{escaped_q}%"])

    where_sql = f"WHERE {' AND '.join(where)}" if where else ""
    params.extend([limit, offset])
    sql = f"""
        SELECT t.id,
               t.slug,
               t.display_name,
               t.category,
               t.subcategory,
               t.status,
               t.tags,
               EXISTS (SELECT 1 FROM signal_snapshot ss WHERE ss.topic_id = t.id LIMIT 1) as has_signals
        FROM topic t
        {where_sql}
        ORDER BY t.display_name ASC
        LIMIT %s OFFSET %s
    """
    return {"items": _safe_query(sql, params)}


@router.post("/api/topics")
def create_topic(payload: CreateTopicRequest):
    from engine.topic_resolver import create_topic as create_topic_impl

    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Title required")

    topic_id = create_topic_impl(payload.title.strip(), category=payload.category)
    try:
        _safe_write(
            """
            INSERT INTO topic_watchlist (topic_id, is_active, added_at)
            VALUES (%s, TRUE, NOW())
            ON CONFLICT (topic_id) DO UPDATE
            SET is_active = TRUE
            """,
            [topic_id],
        )
    except Exception:
        logger.warning(
            "Failed to auto-add topic %s to watchlist", topic_id, exc_info=True
        )
    return {"topic_id": topic_id}


@router.get("/api/topics/{topic_id:int}")
def get_topic(topic_id: int):
    rows = _safe_query(
        """
        SELECT id,
               slug,
               display_name,
               description,
               category,
               subcategory,
               tags,
               status,
               source_config,
               first_detected,
               updated_at
        FROM topic
        WHERE id = %s
        """,
        [topic_id],
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Topic not found")
    topic = rows[0]
    snapshot_sources = _topic_snapshot_sources(topic_id)
    topic["source_config"] = live_source_config(
        topic.get("source_config"),
        snapshot_sources,
    )
    if (
        topic.get("status") == "archived"
        and not snapshot_sources
        and not topic["source_config"]
    ):
        raise HTTPException(
            status_code=404,
            detail="Archived topic has no usable detail history",
        )
    topic.update(_topic_book_note(_topic_primary_asin(topic.get("source_config"))))
    topic.update(_topic_web_intel(topic_id))
    current_corroboration = _topic_current_corroboration(topic_id)
    topic.update(current_corroboration)
    if current_corroboration.get("current_corroboration"):
        topic["current_ai_corroboration"] = current_corroboration[
            "current_corroboration"
        ]
        topic["current_ai_digest"] = build_display_ai_digest(
            "",
            "",
            current_corroboration["current_corroboration"],
        )
    return topic


@router.get("/api/topics/{topic_id:int}/scores")
def topic_scores(topic_id: int, days: int = Query(90, ge=7, le=3650)):
    start_date = date.today() - timedelta(days=days)
    rows = _safe_query(
        """
        SELECT score_date,
               composite_score,
               composite_rank,
               platform_count,
               platform_breadth_score,
               score_7d_change,
               score_30d_change,
               google_trends_velocity,
               reddit_velocity,
               kindle_velocity
        FROM topic_score
        WHERE topic_id = %s AND score_date >= %s
        ORDER BY score_date ASC
        """,
        [topic_id, start_date],
    )
    return {"items": rows}


@router.get("/api/topics/{topic_id:int}/metrics")
def topic_metrics(topic_id: int, days: int = Query(30, ge=7, le=3650)):
    start_date = date.today() - timedelta(days=days)
    rows = _safe_query(
        """
        SELECT source,
               metric_name,
               snapshot_date,
               metric_value,
               metadata
        FROM signal_snapshot
        WHERE topic_id = %s AND snapshot_date >= %s
        ORDER BY snapshot_date ASC
        """,
        [topic_id, start_date],
    )
    return {"items": _overlay_tiktok_keyword_metrics(rows, topic_id, start_date)}


@router.get("/api/topics/{topic_id:int}/latest-signals")
def topic_latest_signals(topic_id: int):
    rows = _safe_query(
        """
        SELECT DISTINCT ON (source, metric_name)
               source, metric_name, metric_value, metadata, snapshot_date
        FROM signal_snapshot
        WHERE topic_id = %s
        ORDER BY source, metric_name, snapshot_date DESC
        """,
        [topic_id],
    )
    return {"items": _overlay_tiktok_keyword_metrics(rows, topic_id, latest_only=True)}


@router.get("/api/topics/{topic_id:int}/data-range")
def topic_data_range(topic_id: int):
    rows = _safe_query(
        """
        SELECT MIN(snapshot_date) as min_date, MAX(snapshot_date) as max_date
        FROM signal_snapshot WHERE topic_id = %s
        """,
        [topic_id],
    )
    if rows and rows[0].get("min_date"):
        return {"min_date": rows[0]["min_date"], "max_date": rows[0]["max_date"]}
    return {
        "min_date": date.today() - timedelta(days=90),
        "max_date": date.today(),
    }


@router.get("/api/topics/{topic_id:int}/reddit/communities")
def topic_reddit_communities(topic_id: int):
    rows = _safe_query(
        """
        WITH latest_snap AS (
            SELECT DISTINCT ON (community_id)
                   community_id, subscribers, active_users,
                   posts_24h, comments_24h, avg_post_score, snapshot_date
            FROM reddit_snapshot
            ORDER BY community_id, snapshot_date DESC
        )
        SELECT rc.subreddit, rs.subscribers, rs.active_users,
               rs.posts_24h, rs.comments_24h, rs.avg_post_score, rs.snapshot_date
        FROM reddit_community rc
        LEFT JOIN latest_snap rs ON rs.community_id = rc.id
        WHERE rc.topic_id = %s AND rc.tracked = TRUE
        ORDER BY rs.subscribers DESC NULLS LAST
        """,
        [topic_id],
    )
    return {"items": rows}


@router.get("/api/topics/{topic_id:int}/reddit/history")
def topic_reddit_history(topic_id: int, days: int = Query(90, ge=7, le=3650)):
    rows = _safe_query(
        """
        SELECT rc.subreddit, rs.snapshot_date, rs.subscribers,
               rs.active_users, rs.posts_24h, rs.comments_24h
        FROM reddit_community rc
        JOIN reddit_snapshot rs ON rs.community_id = rc.id
        WHERE rc.topic_id = %s AND rs.snapshot_date >= %s
        ORDER BY rc.subreddit, rs.snapshot_date ASC
        """,
        [topic_id, date.today() - timedelta(days=days)],
    )
    return {"items": rows}


@router.get("/api/topics/{topic_id:int}/kindle/categories")
def topic_kindle_categories(topic_id: int):
    rows = _safe_query(
        """
        SELECT kc.category_name, kc.amazon_node_id
        FROM kindle_category kc
        WHERE kc.topic_id = %s AND kc.tracked = TRUE
        """,
        [topic_id],
    )
    return {"items": rows}


@router.get("/api/topics/{topic_id:int}/fandom-profile")
def topic_fandom_profile(topic_id: int):
    rows = _safe_query(
        """
        SELECT profile_json, generated_at, model_used
        FROM fandom_profile WHERE topic_id = %s
        """,
        [topic_id],
    )
    return rows[0] if rows else {}


@router.get("/api/topics/{topic_id:int}/adaptations")
def topic_adaptations(topic_id: int):
    rows = _safe_query(
        """
        SELECT * FROM adaptation_signal
        WHERE topic_id = %s
        ORDER BY published_date DESC
        """,
        [topic_id],
    )
    return {"items": rows}


@router.get("/api/topics/{topic_id:int}/watchlist")
def topic_watchlist_state(topic_id: int):
    from api.routes.watchlist import watchlist_supported

    if not watchlist_supported():
        return {"is_active": False}
    rows = _safe_query(
        "SELECT is_active FROM topic_watchlist WHERE topic_id = %s",
        [topic_id],
    )
    if not rows:
        return {"is_active": False}
    return {"is_active": bool(rows[0].get("is_active"))}


@router.post("/api/topics/{topic_id:int}/watchlist")
def topic_watchlist_set(topic_id: int, payload: WatchlistStateRequest):
    from api.routes.watchlist import watchlist_supported

    if not watchlist_supported():
        return {"ok": False}
    if payload.active:
        _safe_transaction(
            [
                (
                    """
                INSERT INTO topic_watchlist (topic_id, is_active, added_at)
                VALUES (%s, TRUE, NOW())
                ON CONFLICT (topic_id) DO UPDATE
                SET is_active = TRUE
                """,
                    [topic_id],
                ),
                (
                    """
                UPDATE discovery_alert
                SET status = 'archived', updated_at = NOW()
                WHERE topic_id = %s AND status = 'dismissed'
                """,
                    [topic_id],
                ),
            ]
        )
    else:
        _safe_transaction(
            [
                (
                    "UPDATE topic_watchlist SET is_active = FALSE WHERE topic_id = %s",
                    [topic_id],
                ),
                (
                    """
                UPDATE discovery_alert
                SET status = 'dismissed', updated_at = NOW()
                WHERE topic_id = %s AND status IN ('new', 'promoted')
                """,
                    [topic_id],
                ),
            ]
        )
    return {"ok": True}


@router.post("/api/topics/{topic_id:int}/setup")
def topic_setup(topic_id: int):
    commands = [
        [PYTHON, "-m", "scripts.resolve_sources", str(topic_id)],
        [PYTHON, "-m", "scripts.investigate", str(topic_id)],
    ]
    job = start_job(commands, label=f"Set up topic {topic_id}")
    return {"job_id": job.id}


@router.post("/api/topics/{topic_id:int}/resolve")
def topic_resolve(topic_id: int):
    job = start_job(
        [[PYTHON, "-m", "scripts.resolve_sources", str(topic_id)]],
        label=f"Resolve sources {topic_id}",
    )
    return {"job_id": job.id}


@router.post("/api/topics/{topic_id:int}/investigate")
def topic_investigate(topic_id: int):
    job = start_job(
        [[PYTHON, "-m", "scripts.investigate", str(topic_id)]],
        label=f"Investigate sources {topic_id}",
    )
    return {"job_id": job.id}


@router.get("/api/topics/active-list")
def active_topics(kindle_only: bool = Query(True)):
    where_kindle = ""
    if kindle_only:
        where_kindle = """
          AND (
            (t.source_config->'keepa'->'asins') IS NOT NULL
            OR EXISTS (
                SELECT 1 FROM signal_snapshot ss
                WHERE ss.topic_id = t.id AND ss.source = 'kindle'
                LIMIT 1
            )
          )
        """
    rows = _safe_query(
        f"""
        SELECT t.id,
               t.display_name,
               t.status,
               t.source_config,
               EXISTS (SELECT 1 FROM signal_snapshot ss WHERE ss.topic_id = t.id LIMIT 1) as has_signals
        FROM topic t
        WHERE t.status = 'active'
          {where_kindle}
        ORDER BY t.display_name ASC
        """
    )
    return {"items": rows}


@router.get("/api/topics/manage")
def manage_topics():
    rows = _safe_query(
        """
        SELECT id, slug, display_name, category, status, aliases, first_detected
        FROM topic ORDER BY display_name
        """
    )
    return {"items": rows}


VALID_TOPIC_STATUSES = {"active", "watching", "paused", "archived", "draft"}


class TopicStatusRequest(BaseModel):
    status: str


@router.post("/api/topics/{topic_id:int}/status")
def update_topic_status(topic_id: int, payload: TopicStatusRequest):
    if payload.status not in VALID_TOPIC_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status. Must be one of: {', '.join(sorted(VALID_TOPIC_STATUSES))}",
        )
    _safe_write(
        "UPDATE topic SET status = %s, updated_at = NOW() WHERE id = %s",
        [payload.status, topic_id],
    )
    return {"ok": True}


class TopicAliasRequest(BaseModel):
    alias: str


@router.post("/api/topics/{topic_id:int}/aliases")
def add_topic_alias(topic_id: int, payload: TopicAliasRequest):
    if not payload.alias.strip():
        raise HTTPException(status_code=400, detail="Alias required")
    _safe_write(
        "UPDATE topic SET aliases = array_append(aliases, %s), updated_at = NOW() WHERE id = %s",
        [payload.alias.strip(), topic_id],
    )
    return {"ok": True}
