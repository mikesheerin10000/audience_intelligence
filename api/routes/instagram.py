from __future__ import annotations

from fastapi import APIRouter, Query

from api.helpers import _safe_query

router = APIRouter()


@router.get("/api/instagram/timeline")
def instagram_timeline(group_id: int = Query(...)):
    rows = _safe_query(
        """
        SELECT snapshot_date,
               AVG(media_count)::bigint as media_count,
               AVG(post_count)::int as post_count,
               AVG(avg_likes)::real as avg_likes,
               AVG(avg_comments)::real as avg_comments,
               AVG(unique_creators)::int as unique_creators,
               AVG(total_likes)::bigint as total_likes
        FROM instagram_hashtag_daily
        WHERE group_id = %s
        GROUP BY snapshot_date
        ORDER BY snapshot_date ASC
        """,
        [group_id],
    )
    return {"items": rows}


@router.get("/api/instagram/groups")
def instagram_groups(tracked_only: bool = Query(True)):
    clause = "WHERE tracked = TRUE" if tracked_only else ""
    rows = _safe_query(
        f"""
        SELECT id, name, hashtags, tracked, topic_id, created_at
        FROM instagram_hashtag_group
        {clause}
        ORDER BY name
        """
    )
    return {"items": rows}
