-- Performance indexes for hot query paths
CREATE INDEX IF NOT EXISTS idx_signal_snapshot_topic_date
    ON signal_snapshot (topic_id, snapshot_date);

CREATE INDEX IF NOT EXISTS idx_topic_score_topic_date
    ON topic_score (topic_id, score_date DESC);

CREATE INDEX IF NOT EXISTS idx_kindle_ranking_category_date
    ON kindle_ranking (category_id, snapshot_date);

CREATE INDEX IF NOT EXISTS idx_discovery_alert_topic_status_date
    ON discovery_alert (topic_id, status, detected_date);
