from __future__ import annotations

from fastapi import Query

from api.helpers import _safe_query
from sources.tiktok import filter_relevant_posts

from .router import router


def _topic_keyword_match_context(
    topic_id: int, *, query_fn=None
) -> tuple[str, str | None]:
    query = query_fn or _safe_query
    rows = query(
        """
        SELECT t.display_name,
               MAX(bm.book_author) AS book_author
        FROM topic t
        LEFT JOIN tiktok_book_mention bm ON bm.topic_id = t.id
        WHERE t.id = %s
        GROUP BY t.id, t.display_name
        """,
        [topic_id],
    )
    row = rows[0] if rows else {}
    title = str(row.get("display_name") or "").strip()
    author = str(row.get("book_author") or "").strip() or None
    return title, author


def topic_keyword_top_posts_by_date(
    topic_id: int, *, query_fn=None
) -> dict[str, list[dict]]:
    query = query_fn or _safe_query
    post_rows = query(
        """
        SELECT snapshot_date, COALESCE(top_posts, '[]'::jsonb) as top_posts
        FROM tiktok_keyword_daily
        WHERE topic_id = %s AND top_posts IS NOT NULL AND top_posts != '[]'::jsonb
        """,
        [topic_id],
    )
    if not post_rows:
        return {}

    title, author = _topic_keyword_match_context(topic_id, query_fn=query)
    posts_by_date: dict[object, dict[str, dict]] = {}
    for pr in post_rows:
        dt = pr["snapshot_date"]
        bucket = posts_by_date.setdefault(dt, {})
        for post in pr["top_posts"]:
            pid = post.get("id")
            if not pid:
                continue
            if pid not in bucket or post.get("views", 0) > bucket[pid].get("views", 0):
                bucket[pid] = post

    filtered_by_date: dict[str, list[dict]] = {}
    for dt, day_posts in posts_by_date.items():
        deduped = list(day_posts.values())
        if title:
            deduped = filter_relevant_posts(deduped, title, author)
        filtered_by_date[str(dt)] = sorted(
            deduped, key=lambda p: p.get("views", 0), reverse=True
        )[:3]
    return filtered_by_date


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
    if not rows:
        return {"items": []}

    filtered_posts_by_date = topic_keyword_top_posts_by_date(topic_id)
    for row in rows:
        top_posts = filtered_posts_by_date.get(str(row["snapshot_date"]), [])
        if (row.get("post_count") or 0) > 0 and not top_posts:
            row["post_count"] = 0
        row["top_posts"] = top_posts

    return {"items": rows}
