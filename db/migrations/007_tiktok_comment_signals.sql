CREATE TABLE IF NOT EXISTS tiktok_comment_signal (
    id              SERIAL PRIMARY KEY,
    post_id         INTEGER NOT NULL REFERENCES tiktok_post(id) ON DELETE CASCADE,
    adaptation_buzz_score REAL,
    top_keywords    TEXT[],
    sample_comments JSONB,
    total_comments_analyzed INTEGER DEFAULT 0,
    analyzed_at     TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (post_id)
);

CREATE INDEX IF NOT EXISTS idx_tiktok_comment_signal_post ON tiktok_comment_signal(post_id);
