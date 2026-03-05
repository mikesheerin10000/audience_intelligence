-- 009: Widen dedup index, backfill legacy alerts, add query indexes.
-- Safe to re-run: all operations are idempotent.

-- Step 1: Widen the unique index to include source_ref (prevents collapsing
-- distinct books/groups that share a title on the same date).
-- Only rebuilds when the old narrower index is detected; no-op once widened.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_indexes
        WHERE indexname = 'uq_discovery_alert_dedup'
          AND indexdef NOT LIKE '%source_ref%'
    ) THEN
        DROP INDEX uq_discovery_alert_dedup;
        CREATE UNIQUE INDEX uq_discovery_alert_dedup
            ON discovery_alert(source, subject_title, source_ref, COALESCE(spike_metric, ''), detected_date);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_indexes WHERE indexname = 'uq_discovery_alert_dedup'
    ) THEN
        CREATE UNIQUE INDEX uq_discovery_alert_dedup
            ON discovery_alert(source, subject_title, source_ref, COALESCE(spike_metric, ''), detected_date);
    END IF;
END $$;

-- Step 2: Insert missing rows from legacy tables (DO NOTHING = safe on re-run).
INSERT INTO discovery_alert
    (source, alert_type, subject_type, subject_title, subject_author,
     source_ref, spike_metric, current_value, avg_7d, avg_30d,
     improvement, details, corroboration, topic_id, detected_date, status,
     created_at, updated_at)
SELECT
    'kindle', 'bsr_spike', 'book',
    kb.title, kb.author,
    jsonb_build_object('book_id', a.book_id, 'category_id', a.category_id, 'asin', a.asin),
    'bsr', a.bsr_current, a.bsr_7d_avg, a.bsr_30d_avg, a.bsr_improvement,
    jsonb_build_object(
        'spike_type', a.spike_type,
        'category_name', kc.category_name,
        'price_current', a.price_current,
        'price_30d_avg', a.price_30d_avg,
        'is_likely_promo', COALESCE(a.is_likely_promo, false)
    ),
    COALESCE(a.corroboration, '{}'::jsonb),
    a.topic_id, a.detected_date, a.status, a.created_at, a.updated_at
FROM kindle_bsr_alert a
JOIN kindle_book kb ON kb.id = a.book_id
JOIN kindle_category kc ON kc.id = a.category_id
ON CONFLICT DO NOTHING;

INSERT INTO discovery_alert
    (source, alert_type, subject_type, subject_title, subject_author,
     source_ref, spike_metric, current_value, avg_7d, avg_30d,
     improvement, details, topic_id, detected_date, status,
     created_at, updated_at)
SELECT
    'tiktok_group', 'hashtag_spike', 'hashtag_group',
    g.name, NULL,
    jsonb_build_object('group_id', a.group_id),
    a.spike_metric, a.current_value, a.avg_7d, a.avg_30d, a.improvement,
    jsonb_build_object('top_posts', COALESCE(a.top_posts, '[]'::jsonb)),
    a.topic_id, a.detected_date, a.status, a.created_at, a.updated_at
FROM tiktok_spike_alert a
JOIN tiktok_hashtag_group g ON g.id = a.group_id
ON CONFLICT DO NOTHING;

-- Step 3: Reconcile status/topic_id for rows that already existed in
-- discovery_alert but have stale state relative to legacy tables.
-- Only updates when the legacy row was modified MORE RECENTLY, so UI triage
-- done after the cutover is never clobbered.
UPDATE discovery_alert da SET
    status     = a.status,
    topic_id   = COALESCE(a.topic_id, da.topic_id),
    updated_at = a.updated_at
FROM kindle_bsr_alert a
JOIN kindle_book kb ON kb.id = a.book_id
WHERE da.source = 'kindle'
  AND da.subject_title = kb.title
  AND da.source_ref->>'asin' = a.asin
  AND da.detected_date = a.detected_date
  AND a.updated_at > da.updated_at;

UPDATE discovery_alert da SET
    status     = a.status,
    topic_id   = COALESCE(a.topic_id, da.topic_id),
    updated_at = a.updated_at
FROM tiktok_spike_alert a
JOIN tiktok_hashtag_group g ON g.id = a.group_id
WHERE da.source = 'tiktok_group'
  AND da.subject_title = g.name
  AND (da.source_ref->>'group_id')::int = a.group_id
  AND da.spike_metric = a.spike_metric
  AND da.detected_date = a.detected_date
  AND a.updated_at > da.updated_at;

-- Step 4: Indexes for new query patterns.
CREATE INDEX IF NOT EXISTS idx_discovery_alert_asin
    ON discovery_alert ((source_ref->>'asin'))
    WHERE source = 'kindle';

CREATE INDEX IF NOT EXISTS idx_discovery_alert_topic
    ON discovery_alert (topic_id)
    WHERE topic_id IS NOT NULL;
