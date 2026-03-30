from __future__ import annotations

import logging
from datetime import timedelta
from typing import Optional

from fastapi import HTTPException, Query
from pydantic import BaseModel

from api.helpers import PYTHON, _safe_query, _safe_write
from api.jobs import start_job
from api.services.tiktok_books import (
    _enrich_alert_status,
    _fuzzy_kindle_matches,
    _get_tiktok_book_corroboration_state,
    _prime_tiktok_book_corroboration,
)
from api.utils.cache import TTLCache

from .router import router

logger = logging.getLogger(__name__)

_spiking_cache = TTLCache(ttl=timedelta(seconds=300))
_SPIKING_CACHE_KEY = "__spiking__"


def _merge_corroboration_payloads(existing, fresh):
    if isinstance(existing, dict) and isinstance(fresh, dict):
        merged = dict(existing)
        merged.update(fresh)
        return merged
    if isinstance(fresh, dict):
        return fresh
    if isinstance(existing, dict):
        return existing
    return fresh or existing


def _merge_corroboration_source_statuses(
    source_statuses, corroboration
) -> dict[str, dict[str, str]] | None:
    if not isinstance(source_statuses, dict):
        source_statuses = {}
    merged = {key: dict(value or {}) for key, value in source_statuses.items()}
    if not isinstance(corroboration, dict):
        return merged or None

    for source, payload in corroboration.items():
        if source == "ai_digest" or not payload:
            continue
        current_status = str((merged.get(source) or {}).get("status") or "")
        if current_status not in {
            "matched",
            "filtered_ambiguous",
            "filtered_low_confidence",
            "unavailable",
            "error",
        }:
            merged[source] = {"status": "matched"}

    return merged or None


def _resolved_tiktok_book_corroboration(existing, async_state):
    if not isinstance(async_state, dict):
        return existing, None

    state_status = str(async_state.get("status") or "")
    fresh_corroboration = (
        async_state.get("corroboration")
        if isinstance(async_state.get("corroboration"), dict)
        else None
    )
    source_statuses = async_state.get("source_statuses")

    if state_status == "ready":
        return (
            fresh_corroboration,
            _merge_corroboration_source_statuses(source_statuses, fresh_corroboration),
        )

    merged_corroboration = _merge_corroboration_payloads(existing, fresh_corroboration)
    return (
        merged_corroboration,
        _merge_corroboration_source_statuses(source_statuses, merged_corroboration),
    )


def _aggregate_book_mentions(rows: list[dict]) -> dict | None:
    if not rows:
        return None

    first_seen = min(
        (r["first_seen"] for r in rows if r.get("first_seen")), default=None
    )
    last_seen = max((r["last_seen"] for r in rows if r.get("last_seen")), default=None)
    topic_id = next((r.get("topic_id") for r in rows if r.get("topic_id")), None)
    book_author = next(
        (r.get("book_author") for r in rows if r.get("book_author")), None
    )

    return {
        "book_title": rows[0]["book_title"],
        "book_author": book_author,
        "post_count": sum(int(r.get("post_count") or 0) for r in rows),
        "total_views": sum(int(r.get("total_views") or 0) for r in rows),
        "first_seen": first_seen,
        "last_seen": last_seen,
        "topic_id": topic_id,
    }


def _snapshot_sort_value(row: dict) -> tuple[str, int]:
    seen_on = str(row.get("snapshot_date") or row.get("post_date") or "")
    return (seen_on, int(row.get("play_count") or 0))


def _group_book_posts(rows: list[dict]) -> list[dict]:
    if not rows:
        return []

    grouped: dict[str, list[dict]] = {}
    for row in rows:
        tiktok_id = str(row.get("tiktok_id") or "")
        key = tiktok_id or f"__row_{len(grouped)}"
        grouped.setdefault(key, []).append(dict(row))

    grouped_posts: list[dict] = []
    for observations in grouped.values():
        observations.sort(key=_snapshot_sort_value, reverse=True)
        latest = observations[0]
        seen_dates = [
            str(observation.get("snapshot_date") or observation.get("post_date") or "")
            for observation in observations
            if observation.get("snapshot_date") or observation.get("post_date")
        ]
        summary = {
            "tiktok_id": latest.get("tiktok_id"),
            "author_id": latest.get("author_id"),
            "author_name": latest.get("author_name"),
            "description": latest.get("description"),
            "play_count": latest.get("play_count"),
            "digg_count": latest.get("digg_count"),
            "share_count": latest.get("share_count"),
            "comment_count": latest.get("comment_count"),
            "post_date": latest.get("post_date"),
            "snapshot_date": latest.get("snapshot_date"),
            "group_id": latest.get("group_id"),
            "book_title": latest.get("book_title"),
            "book_author": latest.get("book_author"),
            "observation_count": len(observations),
            "oldest_observation_date": min(seen_dates) if seen_dates else None,
            "newest_observation_date": max(seen_dates) if seen_dates else None,
            "max_play_count": max(
                int(observation.get("play_count") or 0) for observation in observations
            ),
            "observations": observations,
        }
        grouped_posts.append(summary)

    grouped_posts.sort(
        key=lambda row: (
            int(row.get("max_play_count") or 0),
            str(row.get("newest_observation_date") or ""),
        ),
        reverse=True,
    )
    return grouped_posts


@router.get("/api/tiktok/books")
def tiktok_books(
    group_id: int = Query(...),
    limit: int = Query(20),
):
    limit = min(max(limit, 1), 100)
    rows = _safe_query(
        """
        SELECT book_title, book_author, post_count, total_views,
               first_seen, last_seen, topic_id
        FROM tiktok_book_mention
        WHERE group_id = %s
        ORDER BY total_views DESC
        LIMIT %s
        """,
        [group_id, limit],
    )
    return {"items": rows}


@router.get("/api/tiktok/books/trending")
def tiktok_books_trending(
    limit: int = Query(20),
    sort: str = Query("velocity"),
):
    limit = min(max(limit, 1), 100)
    rows = _safe_query(
        """
        SELECT bm.book_title,
               MAX(bm.book_author) as book_author,
               SUM(bm.post_count) as post_count,
               SUM(bm.total_views) as total_views,
               MIN(bm.first_seen) as first_seen,
               MAX(bm.last_seen) as last_seen,
               COUNT(DISTINCT bm.group_id) as group_count,
               ARRAY_AGG(DISTINCT g.name) as group_names,
               ARRAY_AGG(DISTINCT bm.group_id) as group_ids,
               MAX(bm.topic_id) as topic_id,
               MIN(bm.group_id) as first_group_id,
               CASE WHEN GREATEST(CURRENT_DATE - MIN(bm.first_seen), 1) > 0
                    THEN SUM(bm.total_views)::real / GREATEST(CURRENT_DATE - MIN(bm.first_seen), 1)
                    ELSE 0 END as velocity
        FROM tiktok_book_mention bm
        JOIN tiktok_hashtag_group g ON g.id = bm.group_id
        GROUP BY bm.book_title
        ORDER BY {} DESC
        LIMIT %s
        """.format("velocity" if sort == "velocity" else "last_seen"),
        [limit],
    )
    _enrich_alert_status(rows)

    return {"items": rows}


@router.get("/api/tiktok/books/spiking")
def tiktok_books_spiking():
    from engine.tiktok_book_detector import detect_spiking_books

    results = _spiking_cache.get_or_set(_SPIKING_CACHE_KEY, detect_spiking_books)
    _enrich_alert_status(results)

    return {"items": results}


@router.get("/api/tiktok/books/detail")
def tiktok_book_detail(
    book_title: str = Query(...),
    group_id: list[int] = Query(...),
):
    group_ids = list(dict.fromkeys(group_id))
    group_placeholders = ", ".join(["%s"] * len(group_ids))
    mention_rows = _safe_query(
        f"""
        SELECT book_title, book_author, post_count, total_views,
               first_seen, last_seen, topic_id
        FROM tiktok_book_mention
        WHERE book_title = %s AND group_id IN ({group_placeholders})
        ORDER BY group_id ASC
        """,
        [book_title, *group_ids],
    )
    mention = (
        mention_rows[0]
        if mention_rows and len(group_ids) == 1
        else _aggregate_book_mentions(mention_rows)
    )

    posts = _safe_query(
        f"""
        SELECT tiktok_id, hashtag, author_id, author_name, description,
               play_count, digg_count, share_count, comment_count, post_date,
               snapshot_date, group_id, book_title, book_author
        FROM tiktok_post
        WHERE book_title = %s AND group_id IN ({group_placeholders})
        ORDER BY play_count DESC
        """,
        [book_title, *group_ids],
    )
    posts = _group_book_posts(posts)[:20]

    kindle_signals: list[dict] = []
    corroboration = None
    topic_id = mention["topic_id"] if mention else None

    if topic_id:
        kindle_signals = _safe_query(
            """
            SELECT source, metric_name, snapshot_date, metric_value, metadata
            FROM signal_snapshot
            WHERE topic_id = %s AND source = 'kindle'
            ORDER BY snapshot_date ASC
            """,
            [topic_id],
        )
        asin_rows = _safe_query(
            """
            SELECT source_config->'keepa'->'asins' as asins_val
            FROM topic
            WHERE id = %s AND source_config->'keepa'->'asins' IS NOT NULL
            """,
            [topic_id],
        )
        if asin_rows and asin_rows[0].get("asins_val"):
            raw_asins = asin_rows[0]["asins_val"]
            if isinstance(raw_asins, dict):
                asins = list(raw_asins.keys())
            elif isinstance(raw_asins, list):
                asins = raw_asins
            else:
                asins = []
            if asins:
                placeholders = ", ".join(["%s"] * len(asins))
                corr_rows = _safe_query(
                    f"""
                    SELECT corroboration
                    FROM discovery_alert
                    WHERE source = 'kindle'
                      AND source_ref->>'asin' IN ({placeholders})
                    ORDER BY detected_date DESC
                    LIMIT 1
                    """,
                    asins,
                )
                if corr_rows and corr_rows[0].get("corroboration"):
                    corroboration = corr_rows[0]["corroboration"]

    kindle_matches = _fuzzy_kindle_matches(
        book_title, mention["book_author"] if mention else None
    )
    corroboration_state = _get_tiktok_book_corroboration_state(
        book_title,
        mention["book_author"] if mention else None,
        group_ids,
    )
    corroboration, corroboration_source_statuses = _resolved_tiktok_book_corroboration(
        corroboration,
        corroboration_state,
    )

    comment_signals = _safe_query(
        f"""
        SELECT cs.adaptation_buzz_score, cs.top_keywords, cs.sample_comments,
               cs.total_comments_analyzed, cs.analyzed_at
        FROM tiktok_comment_signal cs
        JOIN tiktok_post p ON p.id = cs.post_id
        WHERE p.book_title = %s AND p.group_id IN ({group_placeholders})
        ORDER BY cs.adaptation_buzz_score DESC
        LIMIT 10
        """,
        [book_title, *group_ids],
    )
    avg_buzz = None
    all_sample_comments: list[str] = []
    if comment_signals:
        scores = [
            r["adaptation_buzz_score"]
            for r in comment_signals
            if r["adaptation_buzz_score"] is not None
        ]
        avg_buzz = round(sum(scores) / len(scores), 1) if scores else None
        for r in comment_signals:
            if r.get("sample_comments"):
                samples = (
                    r["sample_comments"]
                    if isinstance(r["sample_comments"], list)
                    else []
                )
                all_sample_comments.extend(samples)
        all_sample_comments = all_sample_comments[:10]

    return {
        "mention": mention,
        "posts": posts,
        "kindle_signals": kindle_signals,
        "kindle_matches": kindle_matches,
        "corroboration": corroboration,
        "corroboration_state": corroboration_state.get("status"),
        "corroboration_updated_at": corroboration_state.get("updated_at"),
        "corroboration_source_statuses": corroboration_source_statuses,
        "adaptation_buzz_score": avg_buzz,
        "adaptation_sample_comments": all_sample_comments,
    }


class TrackBookRequest(BaseModel):
    book_title: str
    book_author: Optional[str] = None
    group_id: Optional[int] = None
    group_ids: Optional[list[int]] = None
    asin: Optional[str] = None
    auto_setup: bool = False


@router.post("/api/tiktok/books/track")
def tiktok_book_track(payload: TrackBookRequest):
    from engine.topic_resolver import create_topic as create_topic_impl

    group_ids = payload.group_ids or []
    if payload.group_id is not None:
        group_ids = [payload.group_id, *group_ids]
    group_ids = list(dict.fromkeys(group_ids))
    if not group_ids:
        raise HTTPException(status_code=422, detail="group_id or group_ids is required")

    topic_id = create_topic_impl(payload.book_title, category="Books")

    if payload.asin:
        import json

        existing = _safe_query(
            "SELECT source_config FROM topic WHERE id = %s",
            [topic_id],
        )
        config = {}
        if existing and existing[0].get("source_config"):
            raw = existing[0]["source_config"]
            config = raw if isinstance(raw, dict) else json.loads(raw)
        keepa = config.get("keepa", {})
        asins = keepa.get("asins", {})
        if isinstance(asins, list):
            asins = {a: "" for a in asins}
        if payload.asin not in asins:
            asins[payload.asin] = payload.book_title
        keepa["asins"] = asins
        config["keepa"] = keepa
        _safe_write(
            "UPDATE topic SET source_config = %s::jsonb, updated_at = NOW() WHERE id = %s",
            [json.dumps(config), topic_id],
        )

    group_placeholders = ", ".join(["%s"] * len(group_ids))
    _safe_write(
        f"""
        UPDATE tiktok_book_mention SET topic_id = %s
        WHERE book_title = %s AND group_id IN ({group_placeholders}) AND topic_id IS NULL
        """,
        [topic_id, payload.book_title, *group_ids],
    )

    try:
        _safe_write(
            """
            INSERT INTO topic_watchlist (topic_id, is_active, added_at)
            VALUES (%s, TRUE, NOW())
            ON CONFLICT (topic_id) DO UPDATE SET is_active = TRUE
            """,
            [topic_id],
        )
    except Exception:
        logger.warning(
            "Failed to auto-add topic %s to watchlist (tiktok promote)",
            topic_id,
            exc_info=True,
        )

    try:
        _prime_tiktok_book_corroboration(
            payload.book_title,
            payload.book_author,
            group_ids,
        )
    except Exception:
        logger.warning(
            "Failed to prime TikTok book corroboration for %s",
            payload.book_title,
            exc_info=True,
        )

    job_id = None
    if payload.auto_setup:
        commands = [
            [PYTHON, "-m", "scripts.resolve_sources", str(topic_id)],
            [PYTHON, "-m", "scripts.investigate", str(topic_id)],
        ]
        job = start_job(commands, label=f"Auto-setup topic {topic_id}")
        job_id = job.id

    return {"topic_id": topic_id, "job_id": job_id}
