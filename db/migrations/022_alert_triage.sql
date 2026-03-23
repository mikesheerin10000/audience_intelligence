ALTER TABLE discovery_alert
    ADD COLUMN IF NOT EXISTS corroboration_score NUMERIC,
    ADD COLUMN IF NOT EXISTS triage_status TEXT DEFAULT 'pending',
    ADD COLUMN IF NOT EXISTS triage_reasons JSONB DEFAULT '[]',
    ADD COLUMN IF NOT EXISTS triage_source_scores JSONB DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS triaged_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_discovery_alert_triage
    ON discovery_alert(triage_status, corroboration_score DESC);
