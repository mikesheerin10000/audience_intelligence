-- Instagram hashtag group scanning + spike detection tables
-- Mirrors the TikTok pattern (003_tiktok_discovery.sql)

CREATE TABLE IF NOT EXISTS instagram_hashtag_group (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    hashtags    TEXT[] NOT NULL DEFAULT '{}',
    tracked     BOOLEAN NOT NULL DEFAULT TRUE,
    topic_id    INTEGER REFERENCES topic(id),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_ig_group_name
    ON instagram_hashtag_group (name);

CREATE TABLE IF NOT EXISTS instagram_hashtag_daily (
    id              SERIAL PRIMARY KEY,
    group_id        INTEGER NOT NULL REFERENCES instagram_hashtag_group(id),
    hashtag         TEXT NOT NULL,
    media_count     BIGINT NOT NULL DEFAULT 0,
    post_count      INTEGER NOT NULL DEFAULT 0,
    total_likes     BIGINT NOT NULL DEFAULT 0,
    total_comments  BIGINT NOT NULL DEFAULT 0,
    unique_creators INTEGER NOT NULL DEFAULT 0,
    avg_likes       REAL NOT NULL DEFAULT 0,
    avg_comments    REAL NOT NULL DEFAULT 0,
    snapshot_date   DATE NOT NULL,
    captured_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_ig_daily_group_hashtag_date
    ON instagram_hashtag_daily (group_id, hashtag, snapshot_date);

CREATE TABLE IF NOT EXISTS instagram_spike_alert (
    id              SERIAL PRIMARY KEY,
    group_id        INTEGER NOT NULL REFERENCES instagram_hashtag_group(id),
    topic_id        INTEGER REFERENCES topic(id),
    spike_metric    TEXT NOT NULL,
    current_value   REAL,
    avg_7d          REAL,
    avg_30d         REAL,
    improvement     REAL,
    top_posts       JSONB DEFAULT '[]',
    detected_date   DATE NOT NULL,
    status          TEXT NOT NULL DEFAULT 'new',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS instagram_keyword_daily (
    id              SERIAL PRIMARY KEY,
    topic_id        INTEGER NOT NULL REFERENCES topic(id),
    keyword         TEXT NOT NULL,
    post_count      INTEGER NOT NULL DEFAULT 0,
    total_likes     BIGINT NOT NULL DEFAULT 0,
    total_comments  BIGINT NOT NULL DEFAULT 0,
    unique_creators INTEGER NOT NULL DEFAULT 0,
    avg_likes       REAL NOT NULL DEFAULT 0,
    avg_comments    REAL NOT NULL DEFAULT 0,
    snapshot_date   DATE NOT NULL,
    top_posts       JSONB DEFAULT '[]',
    captured_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_ig_keyword_daily_topic_kw_date
    ON instagram_keyword_daily (topic_id, keyword, snapshot_date);

-- Forward-compat: add media_count if table already exists from earlier version
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'instagram_hashtag_daily' AND column_name = 'media_count'
    ) THEN
        ALTER TABLE instagram_hashtag_daily ADD COLUMN media_count BIGINT NOT NULL DEFAULT 0;
    END IF;
END $$;

-- Seed hashtag groups (idempotent via ON CONFLICT)
INSERT INTO instagram_hashtag_group (name, hashtags) VALUES
-- Romance niches (3 hashtags each to fit EnsembleData Wood tier budget)
('BookStagram', '{bookstagram,bookrecs,currentlyreading}'),
('Romance Books', '{romancebooks,romancereads,romancebookstagram}'),
('Spicy Romance', '{spicybooks,spicyromance,spicybookstagram}'),
('Dark Romance', '{darkromance,darkromancebooks,mafiaromance}'),
('Romantasy', '{romantasy,fantasyromance,fantasybooks}'),
('Women in Peril Romance', '{womeninperil,romanticthrillers,romanticsuspense}'),
('Black Romance', '{blackromance,blackauthors,blackbookstagram}'),
('Hallmark Romance', '{hallmarkromance,sweetromance,hallmarkmovies}'),
-- Food niches
('Food', '{foodstagram,homecooking,foodie}'),
('Barbecue', '{bbq,barbecue,grilling}'),
('Home Baking', '{homebaking,baking,bakingfromscratch}'),
('Pro Baking', '{pastry,pastrychef,bakerylife}'),
-- Home niches
('Home Reno', '{homerenovation,homereno,beforeandafter}'),
('Real Estate', '{realestate,realtor,dreamhome}'),
('Family Reno', '{fixerupper,oldhouselove,homerestoration}')
ON CONFLICT (name) DO NOTHING;
