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
-- Romance niches
('BookStagram', '{bookstagram,bookrecs,bookish,currentlyreading,bookworm}'),
('Romance Books', '{romancebooks,romancereads,romancebookstagram,booklover,romancenovels}'),
('Spicy Romance', '{spicybooks,spicyromance,steamyreads,smutbooks,spicybookstagram}'),
('Dark Romance', '{darkromance,darkromancebooks,mafiaromance,bullyromance,morallygrey}'),
('Romantasy', '{romantasy,fantasyromance,fantasybooks,swordsandkisses,faeromance}'),
('Women in Peril Romance', '{womeninperil,romanticthrillers,thrillerbooks,suspenseromance,romanticsuspense}'),
('Black Romance', '{blackromance,blackauthors,blackbookstagram,blacklove,blackromancebooks}'),
('Hallmark Romance', '{hallmarkromance,sweetromance,cleanromance,hallmarkmovies,hallmarkchannel}'),
-- Food niches
('Food', '{foodstagram,homecooking,foodie,cookingathome,recipeideas}'),
('Barbecue', '{bbq,barbecue,grilling,smokedmeat,bbqlife}'),
('Home Baking', '{homebaking,baking,homemade,bakingfromscratch,bakinglove}'),
('Pro Baking', '{pastry,pastrychef,bakerylife,cakedecorating,customcakes}'),
-- Home niches
('Home Reno', '{homerenovation,homereno,beforeandafter,diy,housetohome}'),
('Real Estate', '{realestate,realtor,homesofinstagram,dreamhome,justlisted}'),
('Family Reno', '{familyreno,fixerupper,oldhouselove,homerestoration,houseflip}')
ON CONFLICT (name) DO NOTHING;
