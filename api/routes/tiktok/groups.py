from __future__ import annotations

from fastapi import HTTPException
from pydantic import BaseModel, Field

from api.helpers import _safe_query, _safe_write

from .router import router


class CreateGroupRequest(BaseModel):
    name: str
    hashtags: list[str] = Field(default_factory=list)


class UpdateGroupRequest(BaseModel):
    name: str = None
    hashtags: list[str] = None
    tracked: bool = None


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
