from __future__ import annotations

from fastapi import Query

from api.helpers import _safe_query

from .router import router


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
