from __future__ import annotations

from api.helpers import _safe_query

from .router import router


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
