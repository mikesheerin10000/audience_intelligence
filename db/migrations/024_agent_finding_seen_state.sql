CREATE TABLE IF NOT EXISTS agent_finding_seen_state (
    user_id BIGINT NOT NULL REFERENCES user_account(id) ON DELETE CASCADE,
    topic_id INTEGER NOT NULL REFERENCES topic(id) ON DELETE CASCADE,
    last_seen_alert_id INTEGER NOT NULL,
    last_seen_detected_date DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, topic_id)
);

CREATE INDEX IF NOT EXISTS idx_agent_finding_seen_state_user_id
    ON agent_finding_seen_state(user_id);
