-- TikTok keyword search daily metrics per topic
CREATE TABLE IF NOT EXISTS tiktok_keyword_daily (
    id              SERIAL PRIMARY KEY,
    topic_id        INTEGER NOT NULL REFERENCES topic(id) ON DELETE CASCADE,
    keyword         TEXT NOT NULL,
    post_count      INTEGER DEFAULT 0,
    total_views     BIGINT DEFAULT 0,
    total_likes     BIGINT DEFAULT 0,
    total_shares    BIGINT DEFAULT 0,
    total_comments  BIGINT DEFAULT 0,
    unique_creators INTEGER DEFAULT 0,
    avg_views       REAL DEFAULT 0,
    avg_likes       REAL DEFAULT 0,
    snapshot_date   DATE NOT NULL,
    captured_at     TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (topic_id, keyword, snapshot_date)
);

CREATE INDEX IF NOT EXISTS idx_tiktok_keyword_daily_topic_date
    ON tiktok_keyword_daily (topic_id, snapshot_date DESC);

-- TikTok creator profiles
CREATE TABLE IF NOT EXISTS tiktok_creator (
    id              SERIAL PRIMARY KEY,
    username        TEXT NOT NULL UNIQUE,
    nickname        TEXT,
    follower_count  BIGINT DEFAULT 0,
    following_count BIGINT DEFAULT 0,
    like_count      BIGINT DEFAULT 0,
    video_count     INTEGER DEFAULT 0,
    bio             TEXT,
    last_fetched    TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_tiktok_creator_username
    ON tiktok_creator (username);

-- Link creators to hashtag groups with aggregated stats
CREATE TABLE IF NOT EXISTS tiktok_creator_topic (
    id              SERIAL PRIMARY KEY,
    creator_id      INTEGER NOT NULL REFERENCES tiktok_creator(id) ON DELETE CASCADE,
    group_id        INTEGER NOT NULL REFERENCES tiktok_hashtag_group(id) ON DELETE CASCADE,
    post_count      INTEGER DEFAULT 0,
    total_views     BIGINT DEFAULT 0,
    first_seen      DATE,
    last_seen       DATE,
    UNIQUE (creator_id, group_id)
);

CREATE INDEX IF NOT EXISTS idx_tiktok_creator_topic_group
    ON tiktok_creator_topic (group_id, total_views DESC);
