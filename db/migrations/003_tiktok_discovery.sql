-- TikTok hashtag discovery tables
-- Mirrors the kindle_category / kindle_ranking / kindle_bsr_alert pattern.

CREATE TABLE IF NOT EXISTS tiktok_hashtag_group (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    hashtags    TEXT[] NOT NULL DEFAULT '{}',
    tracked     BOOLEAN DEFAULT TRUE,
    topic_id    INTEGER REFERENCES topic(id) ON DELETE SET NULL,
    first_seen  TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS tiktok_hashtag_daily (
    id              SERIAL PRIMARY KEY,
    group_id        INTEGER NOT NULL REFERENCES tiktok_hashtag_group(id) ON DELETE CASCADE,
    hashtag         TEXT NOT NULL,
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
    UNIQUE (group_id, hashtag, snapshot_date)
);

CREATE INDEX IF NOT EXISTS idx_tiktok_daily_group_date
    ON tiktok_hashtag_daily (group_id, snapshot_date DESC);

CREATE INDEX IF NOT EXISTS idx_tiktok_daily_snapshot_date
    ON tiktok_hashtag_daily (snapshot_date DESC);

CREATE TABLE IF NOT EXISTS tiktok_spike_alert (
    id              SERIAL PRIMARY KEY,
    group_id        INTEGER NOT NULL REFERENCES tiktok_hashtag_group(id) ON DELETE CASCADE,
    spike_metric    TEXT NOT NULL,
    current_value   REAL NOT NULL,
    avg_7d          REAL,
    avg_30d         REAL,
    improvement     REAL,
    top_posts       JSONB DEFAULT '[]'::jsonb,
    topic_id        INTEGER REFERENCES topic(id) ON DELETE SET NULL,
    detected_date   DATE NOT NULL,
    status          TEXT NOT NULL DEFAULT 'new',
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_tiktok_spike_status
    ON tiktok_spike_alert (status);

CREATE INDEX IF NOT EXISTS idx_tiktok_spike_detected
    ON tiktok_spike_alert (detected_date DESC);

CREATE INDEX IF NOT EXISTS idx_tiktok_spike_group
    ON tiktok_spike_alert (group_id, detected_date DESC);
