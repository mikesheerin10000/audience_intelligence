ALTER TABLE tiktok_keyword_daily
    ADD COLUMN IF NOT EXISTS top_posts JSONB DEFAULT '[]';
