CREATE TABLE IF NOT EXISTS tiktok_post (
    id              SERIAL PRIMARY KEY,
    tiktok_id       TEXT NOT NULL,
    group_id        INTEGER NOT NULL REFERENCES tiktok_hashtag_group(id) ON DELETE CASCADE,
    hashtag         TEXT NOT NULL,
    author_id       TEXT,
    author_name     TEXT,
    description     TEXT,
    play_count      BIGINT DEFAULT 0,
    digg_count      BIGINT DEFAULT 0,
    share_count     BIGINT DEFAULT 0,
    comment_count   BIGINT DEFAULT 0,
    created_at_ts   BIGINT,
    post_date       DATE,
    snapshot_date   DATE NOT NULL,
    captured_at     TIMESTAMPTZ DEFAULT NOW(),

    UNIQUE(tiktok_id, group_id)
);

CREATE INDEX IF NOT EXISTS idx_tiktok_post_group_views
    ON tiktok_post (group_id, play_count DESC);

CREATE INDEX IF NOT EXISTS idx_tiktok_post_group_date
    ON tiktok_post (group_id, post_date DESC);

-- ON CONFLICT: update stats using GREATEST (counts only go up)
-- This is handled in the upsert query, not as a table constraint.
