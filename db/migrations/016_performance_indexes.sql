-- Performance indexes for slow page loads
-- Uses CONCURRENTLY to avoid blocking writes on live DB

-- Kindle / Dashboard: discovery_alert filtered by status + date ordering
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_discovery_alert_status_date
    ON discovery_alert (status, detected_date DESC);

-- Instagram: heatmap CTE scans 30 days of hashtag_daily
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_ig_hashtag_daily_snapshot
    ON instagram_hashtag_daily (snapshot_date DESC);

-- Instagram: spike alerts filtered by date
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_ig_spike_alert_detected
    ON instagram_spike_alert (detected_date DESC);

-- Instagram: cross-platform query groups by group_id + date range
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_ig_hashtag_daily_group_snapshot
    ON instagram_hashtag_daily (group_id, snapshot_date DESC);

-- TikTok: spiking detector bulk query (date range scan filtered to book posts)
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_tiktok_post_date_book
    ON tiktok_post (post_date, book_title)
    WHERE book_title IS NOT NULL;

-- TikTok: book_mention lookups by topic_id for cross-platform joins
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_tiktok_book_mention_topic_lastseen
    ON tiktok_book_mention (topic_id, last_seen DESC)
    WHERE topic_id IS NOT NULL;
