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


_HEATMAP_SQL = """
WITH daily AS (
    SELECT d.group_id,
           d.snapshot_date,
           AVG(d.media_count) as media_count,
           AVG(d.avg_likes) as avg_likes,
           AVG(d.post_count) as post_count,
           AVG(d.unique_creators) as unique_creators
    FROM instagram_hashtag_daily d
    JOIN instagram_hashtag_group g ON g.id = d.group_id
    WHERE g.tracked = TRUE
      AND d.snapshot_date >= CURRENT_DATE - INTERVAL '30 days'
    GROUP BY d.group_id, d.snapshot_date
),
aggs AS (
    SELECT group_id,
           AVG(CASE WHEN snapshot_date >= CURRENT_DATE - 7
               THEN media_count END) as media_count_7d,
           AVG(media_count) as media_count_30d,
           AVG(CASE WHEN snapshot_date >= CURRENT_DATE - 7
               THEN avg_likes END) as avg_likes_7d,
           AVG(avg_likes) as avg_likes_30d,
           AVG(CASE WHEN snapshot_date >= CURRENT_DATE - 7
               THEN post_count END) as post_count_7d,
           AVG(post_count) as post_count_30d,
           AVG(CASE WHEN snapshot_date >= CURRENT_DATE - 7
               THEN unique_creators END) as creators_7d,
           AVG(unique_creators) as creators_30d,
           MAX(snapshot_date) as last_scan,
           COUNT(DISTINCT snapshot_date) as days_with_data
    FROM daily
    GROUP BY group_id
)
SELECT g.id, g.name, g.hashtags, g.topic_id,
       ROUND(a.media_count_7d::numeric, 1) as media_count_7d,
       ROUND(a.media_count_30d::numeric, 1) as media_count_30d,
       ROUND(a.avg_likes_7d::numeric, 1) as avg_likes_7d,
       ROUND(a.avg_likes_30d::numeric, 1) as avg_likes_30d,
       ROUND(a.post_count_7d::numeric, 1) as post_count_7d,
       ROUND(a.post_count_30d::numeric, 1) as post_count_30d,
       ROUND(a.creators_7d::numeric, 1) as creators_7d,
       ROUND(a.creators_30d::numeric, 1) as creators_30d,
       a.last_scan,
       a.days_with_data,
       CASE WHEN a.media_count_30d > 0
            THEN ROUND((a.media_count_7d / a.media_count_30d)::numeric, 2)
            ELSE NULL END as media_count_ratio,
       CASE WHEN a.avg_likes_30d > 0
            THEN ROUND((a.avg_likes_7d / a.avg_likes_30d)::numeric, 2)
            ELSE NULL END as avg_likes_ratio,
       CASE WHEN a.post_count_30d > 0
            THEN ROUND((a.post_count_7d / a.post_count_30d)::numeric, 2)
            ELSE NULL END as post_count_ratio,
       CASE WHEN a.creators_30d > 0
            THEN ROUND((a.creators_7d / a.creators_30d)::numeric, 2)
            ELSE NULL END as creators_ratio
FROM instagram_hashtag_group g
LEFT JOIN aggs a ON a.group_id = g.id
WHERE g.tracked = TRUE
ORDER BY g.name
"""


@router.get("/api/instagram/heatmap")
def instagram_heatmap():
    rows = _safe_query(_HEATMAP_SQL)
    return {"items": rows}


@router.get("/api/instagram/alerts")
def instagram_alerts():
    rows = _safe_query(
        """
        SELECT sa.id, sa.group_id, g.name as group_name, g.topic_id,
               sa.spike_metric, sa.current_value, sa.avg_7d, sa.avg_30d,
               sa.improvement, sa.detected_date, sa.status
        FROM instagram_spike_alert sa
        JOIN instagram_hashtag_group g ON g.id = sa.group_id
        WHERE sa.detected_date >= CURRENT_DATE - INTERVAL '30 days'
        ORDER BY sa.detected_date DESC, sa.improvement DESC
        """
    )
    return {"items": rows}


@router.get("/api/instagram/cross-platform")
def instagram_cross_platform():
    rows = _safe_query(
        """
        WITH ig_topics AS (
            SELECT id as ig_group_id, name as ig_group_name, topic_id
            FROM instagram_hashtag_group
            WHERE tracked = TRUE AND topic_id IS NOT NULL
        ),
        ig_daily AS (
            SELECT d.group_id,
                   d.snapshot_date,
                   AVG(d.media_count) as media_count,
                   AVG(d.avg_likes) as avg_likes
            FROM instagram_hashtag_daily d
            WHERE d.snapshot_date >= CURRENT_DATE - 30
            GROUP BY d.group_id, d.snapshot_date
        ),
        ig_engagement AS (
            SELECT group_id,
                   AVG(CASE WHEN snapshot_date >= CURRENT_DATE - 7
                       THEN media_count END) as media_7d,
                   AVG(media_count) as media_30d,
                   AVG(CASE WHEN snapshot_date >= CURRENT_DATE - 7
                       THEN avg_likes END) as likes_7d,
                   AVG(avg_likes) as likes_30d
            FROM ig_daily
            GROUP BY group_id
        ),
        tt_books AS (
            SELECT topic_id, book_title, total_views, last_seen, post_count
            FROM tiktok_book_mention
            WHERE topic_id IS NOT NULL
              AND last_seen >= CURRENT_DATE - INTERVAL '30 days'
        ),
        tt_spikes AS (
            SELECT DISTINCT ON (subject_title, topic_id)
                   subject_title as book_title,
                   topic_id,
                   improvement,
                   detected_date
            FROM discovery_alert
            WHERE source = 'tiktok_book'
              AND detected_date >= CURRENT_DATE - INTERVAL '30 days'
              AND status != 'dismissed'
            ORDER BY subject_title, topic_id, detected_date DESC
        )
        SELECT it.ig_group_id, it.ig_group_name, it.topic_id,
               ROUND((ie.media_7d / NULLIF(ie.media_30d, 0))::numeric, 2)
                   as ig_media_ratio,
               ROUND((ie.likes_7d / NULLIF(ie.likes_30d, 0))::numeric, 2)
                   as ig_likes_ratio,
               COALESCE(
                   json_agg(DISTINCT jsonb_build_object(
                       'book_title', tb.book_title,
                       'total_views', tb.total_views,
                       'post_count', tb.post_count,
                       'is_spiking', ts.book_title IS NOT NULL,
                       'improvement', ts.improvement,
                       'spike_date', ts.detected_date
                   )) FILTER (WHERE tb.book_title IS NOT NULL),
                   '[]'
               ) as tiktok_books
        FROM ig_topics it
        LEFT JOIN tt_books tb ON tb.topic_id = it.topic_id
        LEFT JOIN tt_spikes ts ON ts.book_title = tb.book_title
                              AND ts.topic_id = it.topic_id
        LEFT JOIN ig_engagement ie ON ie.group_id = it.ig_group_id
        GROUP BY it.ig_group_id, it.ig_group_name, it.topic_id,
                 ie.media_7d, ie.media_30d, ie.likes_7d, ie.likes_30d
        """
    )
    return {"items": rows}
