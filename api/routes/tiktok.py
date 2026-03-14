from __future__ import annotations

import copy
import logging
import threading
import time
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from rapidfuzz import fuzz
from rapidfuzz import process as fuzz_process

from api.helpers import PYTHON, _safe_query, _safe_write
from api.jobs import start_job

logger = logging.getLogger(__name__)

router = APIRouter()

_spiking_cache: tuple[list | None, float] = (None, 0)
_spiking_lock = threading.Lock()
SPIKING_CACHE_TTL = 300  # 5 minutes


def _enrich_alert_status(
    rows: list[dict], title_key: str = "book_title", source: str = "tiktok_book"
):
    if not rows:
        return
    titles = [r[title_key] for r in rows]
    placeholders = ", ".join(["%s"] * len(titles))
    alert_rows = _safe_query(
        f"""
        SELECT subject_title, status, topic_id
        FROM discovery_alert
        WHERE source = %s
          AND subject_title IN ({placeholders})
        ORDER BY detected_date DESC
        """,
        [source] + titles,
    )
    alert_map: dict = {}
    for r in alert_rows or []:
        title = r["subject_title"]
        if title not in alert_map:
            alert_map[title] = {
                "alert_status": r["status"],
                "topic_id": r.get("topic_id"),
            }

    topic_ids = set()
    for r in rows:
        info = alert_map.get(r[title_key], {})
        r["alert_status"] = info.get("alert_status")
        if not r.get("topic_id"):
            r["topic_id"] = info.get("topic_id")
        if r.get("topic_id"):
            topic_ids.add(r["topic_id"])

    watchlist_active: dict[int, bool] = {}
    if topic_ids:
        tid_list = list(topic_ids)
        tid_ph = ", ".join(["%s"] * len(tid_list))
        try:
            wl_rows = _safe_query(
                f"SELECT topic_id, is_active FROM topic_watchlist WHERE topic_id IN ({tid_ph})",
                tid_list,
            )
            for wr in wl_rows or []:
                watchlist_active[wr["topic_id"]] = bool(wr["is_active"])
        except HTTPException as exc:
            if "topic_watchlist" not in str(exc.detail):
                raise

    for r in rows:
        tid = r.get("topic_id")
        r["watchlist_active"] = watchlist_active.get(tid, False) if tid else False


# --- Groups ---


@router.get("/api/tiktok/groups")
def tiktok_groups():
    rows = _safe_query(
        """
        SELECT g.*,
               COALESCE(d.days_with_data, 0) as days_with_data
        FROM tiktok_hashtag_group g
        LEFT JOIN (
            SELECT group_id, COUNT(DISTINCT snapshot_date) as days_with_data
            FROM tiktok_hashtag_daily
            GROUP BY group_id
        ) d ON d.group_id = g.id
        ORDER BY g.name
        """
    )
    return {"items": rows}


class CreateGroupRequest(BaseModel):
    name: str
    hashtags: list[str] = Field(default_factory=list)


@router.post("/api/tiktok/groups")
def tiktok_create_group(payload: CreateGroupRequest):
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="Name is required")
    cleaned = [h.strip().lstrip("#").lower() for h in payload.hashtags if h.strip()]
    if not cleaned:
        raise HTTPException(status_code=400, detail="At least one hashtag is required")
    rows = _safe_write(
        """
        INSERT INTO tiktok_hashtag_group (name, hashtags, tracked)
        VALUES (%s, %s, TRUE)
        RETURNING id
        """,
        (payload.name.strip(), cleaned),
    )
    group_id = rows[0]["id"] if rows else None
    return {"id": group_id, "ok": True}


class UpdateGroupRequest(BaseModel):
    name: str = None
    hashtags: list[str] = None
    tracked: bool = None


@router.put("/api/tiktok/groups/{group_id}")
def tiktok_update_group(group_id: int, payload: UpdateGroupRequest):
    updates = []
    params = []
    if payload.name is not None:
        updates.append("name = %s")
        params.append(payload.name.strip())
    if payload.hashtags is not None:
        cleaned = [h.strip().lstrip("#").lower() for h in payload.hashtags if h.strip()]
        updates.append("hashtags = %s")
        params.append(cleaned)
    if payload.tracked is not None:
        updates.append("tracked = %s")
        params.append(payload.tracked)
    if not updates:
        return {"ok": True}
    params.append(group_id)
    _safe_write(
        f"UPDATE tiktok_hashtag_group SET {', '.join(updates)} WHERE id = %s",
        params,
    )
    return {"ok": True}


@router.delete("/api/tiktok/groups/{group_id}")
def tiktok_delete_group(group_id: int):
    _safe_write("DELETE FROM tiktok_hashtag_group WHERE id = %s", [group_id])
    return {"ok": True}


# --- Timeline ---


@router.get("/api/tiktok/timeline")
def tiktok_timeline(group_id: int = Query(...)):
    rows = _safe_query(
        """
        SELECT snapshot_date,
               SUM(post_count) as post_count,
               AVG(avg_views)::real as avg_views,
               AVG(avg_likes)::real as avg_likes,
               SUM(unique_creators) as unique_creators,
               SUM(total_views) as total_views,
               SUM(total_likes) as total_likes
        FROM tiktok_hashtag_daily
        WHERE group_id = %s
        GROUP BY snapshot_date
        ORDER BY snapshot_date ASC
        """,
        [group_id],
    )
    return {"items": rows}


@router.get("/api/tiktok/timeline/by-hashtag")
def tiktok_timeline_by_hashtag(group_id: int = Query(...)):
    rows = _safe_query(
        """
        SELECT hashtag, snapshot_date,
               post_count, avg_views::real as avg_views,
               avg_likes::real as avg_likes,
               unique_creators, total_views, total_likes
        FROM tiktok_hashtag_daily
        WHERE group_id = %s
        ORDER BY hashtag, snapshot_date ASC
        """,
        [group_id],
    )
    by_hashtag: dict[str, list] = {}
    for r in rows:
        by_hashtag.setdefault(r["hashtag"], []).append(r)
    return {"by_hashtag": by_hashtag}


# --- Books ---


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
    global _spiking_cache
    cached_results, cached_ts = _spiking_cache
    if cached_results is not None and time.time() - cached_ts < SPIKING_CACHE_TTL:
        results = copy.deepcopy(cached_results)
    else:
        with _spiking_lock:
            cached_results, cached_ts = _spiking_cache
            if (
                cached_results is not None
                and time.time() - cached_ts < SPIKING_CACHE_TTL
            ):
                results = copy.deepcopy(cached_results)
            else:
                from engine.tiktok_book_detector import detect_spiking_books

                results = detect_spiking_books()
                _spiking_cache = (copy.deepcopy(results), time.time())

    _enrich_alert_status(results)

    return {"items": results}


def _fuzzy_kindle_matches(title: str, limit: int = 5) -> list[dict]:
    books = _safe_query("SELECT id, asin, title, author FROM kindle_book ORDER BY id")
    if not books:
        return []
    choices = {i: b["title"] for i, b in enumerate(books)}
    results = fuzz_process.extract(
        title, choices, scorer=fuzz.token_sort_ratio, limit=limit, score_cutoff=50
    )
    matches = []
    for match_title, score, idx in results:
        b = books[idx]
        matches.append(
            {
                "id": b["id"],
                "asin": b["asin"],
                "title": b["title"],
                "author": b["author"],
                "score": round(score, 1),
            }
        )
    return matches


@router.get("/api/tiktok/books/detail")
def tiktok_book_detail(
    book_title: str = Query(...),
    group_id: int = Query(...),
):
    mention_rows = _safe_query(
        """
        SELECT book_title, book_author, post_count, total_views,
               first_seen, last_seen, topic_id
        FROM tiktok_book_mention
        WHERE book_title = %s AND group_id = %s
        """,
        [book_title, group_id],
    )
    mention = mention_rows[0] if mention_rows else None

    posts = _safe_query(
        """
        SELECT tiktok_id, hashtag, author_id, author_name, description,
               play_count, digg_count, share_count, comment_count, post_date,
               book_title, book_author
        FROM tiktok_post
        WHERE book_title = %s AND group_id = %s
        ORDER BY play_count DESC
        LIMIT 20
        """,
        [book_title, group_id],
    )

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

    kindle_matches = _fuzzy_kindle_matches(book_title)

    comment_signals = _safe_query(
        """
        SELECT cs.adaptation_buzz_score, cs.top_keywords, cs.sample_comments,
               cs.total_comments_analyzed, cs.analyzed_at
        FROM tiktok_comment_signal cs
        JOIN tiktok_post p ON p.id = cs.post_id
        WHERE p.book_title = %s AND p.group_id = %s
        ORDER BY cs.adaptation_buzz_score DESC
        LIMIT 10
        """,
        [book_title, group_id],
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
        "adaptation_buzz_score": avg_buzz,
        "adaptation_sample_comments": all_sample_comments,
    }


class TrackBookRequest(BaseModel):
    book_title: str
    group_id: int
    asin: Optional[str] = None
    auto_setup: bool = False


@router.post("/api/tiktok/books/track")
def tiktok_book_track(payload: TrackBookRequest):
    from engine.topic_resolver import create_topic as create_topic_impl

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

    _safe_write(
        """
        UPDATE tiktok_book_mention SET topic_id = %s
        WHERE book_title = %s AND group_id = %s AND topic_id IS NULL
        """,
        [topic_id, payload.book_title, payload.group_id],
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

    job_id = None
    if payload.auto_setup:
        commands = [
            [PYTHON, "-m", "scripts.resolve_sources", str(topic_id)],
            [PYTHON, "-m", "scripts.investigate", str(topic_id)],
        ]
        job = start_job(commands, label=f"Auto-setup topic {topic_id}")
        job_id = job.id

    return {"topic_id": topic_id, "job_id": job_id}


# --- Posts ---


@router.get("/api/tiktok/posts")
def tiktok_posts(
    group_id: int = Query(...),
    start_date: str = Query(None),
    end_date: str = Query(None),
    limit: int = Query(20),
):
    limit = min(max(limit, 1), 100)
    clauses = ["group_id = %s"]
    params: list = [group_id]
    if start_date:
        clauses.append("post_date >= %s")
        params.append(start_date)
    if end_date:
        clauses.append("post_date <= %s")
        params.append(end_date)
    params.append(limit)
    rows = _safe_query(
        f"""
        SELECT tiktok_id, hashtag, author_id, author_name, description,
               play_count, digg_count, share_count, comment_count, post_date,
               book_title, book_author
        FROM tiktok_post
        WHERE {" AND ".join(clauses)}
        ORDER BY play_count DESC
        LIMIT %s
        """,
        params,
    )
    return {"items": rows}


# --- Stats ---


@router.get("/api/tiktok/groups/stats")
def tiktok_group_stats():
    rows = _safe_query(
        """
        SELECT g.id, g.name, g.tracked, g.hashtags,
               COUNT(DISTINCT d.snapshot_date) as days_with_data,
               MIN(d.snapshot_date) as first_scan,
               MAX(d.snapshot_date) as last_scan
        FROM tiktok_hashtag_group g
        LEFT JOIN tiktok_hashtag_daily d ON d.group_id = g.id
        GROUP BY g.id, g.name, g.tracked, g.hashtags
        ORDER BY g.name
        """
    )
    return {"items": rows}


# --- Creators ---


@router.get("/api/tiktok/creators")
def tiktok_creators(
    group_id: int = Query(...),
    limit: int = Query(10),
):
    limit = min(max(limit, 1), 50)
    rows = _safe_query(
        """
        SELECT c.username, c.nickname, c.follower_count, c.following_count,
               c.like_count, c.video_count, c.bio,
               ct.post_count, ct.total_views, ct.first_seen, ct.last_seen
        FROM tiktok_creator_topic ct
        JOIN tiktok_creator c ON c.id = ct.creator_id
        WHERE ct.group_id = %s
        ORDER BY ct.total_views DESC
        LIMIT %s
        """,
        [group_id, limit],
    )
    return {"items": rows}


# --- Keyword Timeline ---


@router.get("/api/tiktok/keyword-timeline")
def tiktok_keyword_timeline(
    topic_id: int = Query(...),
):
    rows = _safe_query(
        """
        SELECT snapshot_date,
               SUM(post_count)::int as post_count,
               SUM(total_views)::bigint as total_views,
               SUM(total_likes)::bigint as total_likes,
               SUM(total_shares)::bigint as total_shares,
               SUM(total_comments)::bigint as total_comments,
               SUM(unique_creators)::int as unique_creators,
               (CASE WHEN SUM(post_count) > 0
                     THEN SUM(total_views)::real / SUM(post_count)
                     ELSE 0 END) as avg_views,
               (CASE WHEN SUM(post_count) > 0
                     THEN SUM(total_likes)::real / SUM(post_count)
                     ELSE 0 END) as avg_likes
        FROM tiktok_keyword_daily d
        WHERE topic_id = %s
        GROUP BY snapshot_date
        ORDER BY snapshot_date ASC
        """,
        [topic_id],
    )

    # Fetch top_posts separately and merge (dedupe by id, rank by views, limit 3)
    post_rows = _safe_query(
        """
        SELECT snapshot_date, COALESCE(top_posts, '[]'::jsonb) as top_posts
        FROM tiktok_keyword_daily
        WHERE topic_id = %s AND top_posts IS NOT NULL AND top_posts != '[]'::jsonb
        """,
        [topic_id],
    )
    posts_by_date: dict = {}
    for pr in post_rows:
        dt = pr["snapshot_date"]
        bucket = posts_by_date.setdefault(dt, {})
        for post in pr["top_posts"]:
            pid = post.get("id")
            if not pid:
                continue
            if pid not in bucket or post.get("views", 0) > bucket[pid].get("views", 0):
                bucket[pid] = post

    for row in rows:
        day_posts = posts_by_date.get(row["snapshot_date"], {})
        deduped = sorted(
            day_posts.values(), key=lambda p: p.get("views", 0), reverse=True
        )
        row["top_posts"] = deduped[:3]

    return {"items": rows}
