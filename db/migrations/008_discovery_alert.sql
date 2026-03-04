CREATE TABLE IF NOT EXISTS discovery_alert (
    id              SERIAL PRIMARY KEY,
    source          TEXT NOT NULL,
    alert_type      TEXT NOT NULL,
    subject_type    TEXT NOT NULL,
    subject_title   TEXT NOT NULL,
    subject_author  TEXT,
    source_ref      JSONB NOT NULL DEFAULT '{}',
    spike_metric    TEXT,
    current_value   NUMERIC,
    avg_7d          NUMERIC,
    avg_30d         NUMERIC,
    improvement     NUMERIC,
    details         JSONB DEFAULT '{}',
    corroboration   JSONB DEFAULT '{}',
    topic_id        INTEGER REFERENCES topic(id),
    detected_date   DATE NOT NULL,
    status          TEXT NOT NULL DEFAULT 'new',
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_discovery_alert_dedup
    ON discovery_alert(source, subject_title, COALESCE(spike_metric, ''), detected_date);

CREATE INDEX IF NOT EXISTS idx_discovery_alert_status ON discovery_alert(status);
CREATE INDEX IF NOT EXISTS idx_discovery_alert_source ON discovery_alert(source);
CREATE INDEX IF NOT EXISTS idx_discovery_alert_detected ON discovery_alert(detected_date DESC);
CREATE INDEX IF NOT EXISTS idx_discovery_alert_subject ON discovery_alert(subject_type, subject_title);
