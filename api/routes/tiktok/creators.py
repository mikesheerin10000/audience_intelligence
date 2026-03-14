from __future__ import annotations

from fastapi import Query

from api.helpers import _safe_query

from .router import router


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
