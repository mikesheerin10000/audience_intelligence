-- Add source_config JSONB column to topic table
-- Stores per-source identifiers (Wikipedia articles, AO3 tags, Goodreads book_id, etc.)
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'topic' AND column_name = 'source_config'
    ) THEN
        ALTER TABLE topic ADD COLUMN source_config JSONB DEFAULT '{}';
    END IF;
END $$;
