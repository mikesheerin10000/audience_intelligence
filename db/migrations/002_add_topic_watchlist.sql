-- Topic watchlist + Daily Brief read state
-- Keeps "what I decided to track" separate from `topic.status`.

CREATE TABLE IF NOT EXISTS topic_watchlist (
    topic_id                 INTEGER PRIMARY KEY REFERENCES topic(id) ON DELETE CASCADE,
    is_active                BOOLEAN DEFAULT TRUE,
    sort_order               INTEGER DEFAULT 0,
    added_at                 TIMESTAMPTZ DEFAULT NOW(),
    last_seen_snapshot_date  DATE,
    last_seen_at             TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_topic_watchlist_active ON topic_watchlist(is_active, sort_order);
