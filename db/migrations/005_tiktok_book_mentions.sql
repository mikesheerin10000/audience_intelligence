-- Add book extraction columns to tiktok_post
ALTER TABLE tiktok_post ADD COLUMN IF NOT EXISTS book_title TEXT;
ALTER TABLE tiktok_post ADD COLUMN IF NOT EXISTS book_author TEXT;

-- Aggregate table: one row per book per group
CREATE TABLE IF NOT EXISTS tiktok_book_mention (
    id              SERIAL PRIMARY KEY,
    group_id        INTEGER NOT NULL REFERENCES tiktok_hashtag_group(id) ON DELETE CASCADE,
    book_title      TEXT NOT NULL,
    book_author     TEXT,
    first_seen      DATE NOT NULL,
    last_seen       DATE NOT NULL,
    post_count      INTEGER NOT NULL DEFAULT 1,
    total_views     BIGINT NOT NULL DEFAULT 0,
    topic_id        INTEGER REFERENCES topic(id) ON DELETE SET NULL,

    UNIQUE(group_id, book_title)
);

CREATE INDEX IF NOT EXISTS idx_tiktok_book_mention_group_views
    ON tiktok_book_mention (group_id, total_views DESC);
