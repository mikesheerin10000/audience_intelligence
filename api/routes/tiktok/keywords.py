from __future__ import annotations

from fastapi import Query

from api.helpers import _safe_query

from .router import router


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
