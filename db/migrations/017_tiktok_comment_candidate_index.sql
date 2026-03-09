-- Index for daily comment candidate query:
-- WHERE group_id = ? AND book_title IS NOT NULL AND post_date >= CURRENT_DATE - 30
-- ORDER BY play_count DESC LIMIT 5
-- with anti-join to tiktok_comment_signal
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_tiktok_post_comment_candidates
    ON tiktok_post (group_id, play_count DESC)
    WHERE book_title IS NOT NULL;
