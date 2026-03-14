from __future__ import annotations

from fastapi import Query

from api.helpers import _safe_query

from .router import router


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
