-- Add composite index covering (topic_id, source, metric_name, snapshot_date)
-- This is the hot path for nearly every dashboard/daily-brief/backtest query
-- that filters on metric_name but only has an index on (topic_id, source, snapshot_date).
-- Uses CONCURRENTLY to avoid blocking writes on live DB.

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_signal_snapshot_topic_source_metric_date
    ON signal_snapshot (topic_id, source, metric_name, snapshot_date DESC);
