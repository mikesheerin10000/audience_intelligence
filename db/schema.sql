CREATE TABLE topic (
    id              SERIAL PRIMARY KEY,
    slug            TEXT UNIQUE NOT NULL,
    display_name    TEXT NOT NULL,
    aliases         TEXT[] DEFAULT '{}',
    category        TEXT,
    subcategory     TEXT,
    tags            TEXT[] DEFAULT '{}',
    description     TEXT,
    tv_format_notes TEXT,
    source_config   JSONB DEFAULT '{}',
    first_detected  TIMESTAMPTZ DEFAULT NOW(),
    status          TEXT DEFAULT 'active',
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_topic_category ON topic(category);
CREATE INDEX idx_topic_status ON topic(status);

CREATE TABLE topic_watchlist (
    topic_id                 INTEGER PRIMARY KEY REFERENCES topic(id) ON DELETE CASCADE,
    is_active                BOOLEAN DEFAULT TRUE,
    sort_order               INTEGER DEFAULT 0,
    added_at                 TIMESTAMPTZ DEFAULT NOW(),
    last_seen_snapshot_date  DATE,
    last_seen_at             TIMESTAMPTZ
);

CREATE INDEX idx_topic_watchlist_active ON topic_watchlist(is_active, sort_order);

CREATE TABLE signal_snapshot (
    id              SERIAL PRIMARY KEY,
    topic_id        INTEGER REFERENCES topic(id),
    source          TEXT NOT NULL,
    metric_name     TEXT NOT NULL,
    metric_value    NUMERIC,
    metadata        JSONB DEFAULT '{}',
    snapshot_date   DATE NOT NULL,
    captured_at     TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(topic_id, source, metric_name, snapshot_date)
);

CREATE INDEX idx_signal_topic_source ON signal_snapshot(topic_id, source, snapshot_date);
CREATE INDEX idx_signal_snapshot_topic_source_metric_date ON signal_snapshot(topic_id, source, metric_name, snapshot_date DESC);
CREATE INDEX idx_signal_date ON signal_snapshot(snapshot_date DESC);
CREATE INDEX idx_signal_source ON signal_snapshot(source);

CREATE TABLE topic_score (
    id                      SERIAL PRIMARY KEY,
    topic_id                INTEGER REFERENCES topic(id),
    score_date              DATE NOT NULL,
    google_trends_velocity  NUMERIC,
    youtube_velocity        NUMERIC,
    reddit_velocity         NUMERIC,
    kindle_velocity         NUMERIC,
    tiktok_velocity         NUMERIC,
    platform_count          INTEGER DEFAULT 0,
    platform_breadth_score  NUMERIC DEFAULT 0,
    composite_score         NUMERIC DEFAULT 0,
    composite_rank          INTEGER,
    score_7d_change         NUMERIC,
    score_30d_change        NUMERIC,
    UNIQUE(topic_id, score_date)
);

CREATE INDEX idx_score_date_rank ON topic_score(score_date DESC, composite_rank);

CREATE TABLE google_trends_discovery (
    id              SERIAL PRIMARY KEY,
    query_category  TEXT NOT NULL,
    topic_title     TEXT NOT NULL,
    topic_type      TEXT,
    growth_label    TEXT,
    interest_value  INTEGER,
    related_queries TEXT[] DEFAULT '{}',
    discovery_date  DATE NOT NULL,
    topic_id        INTEGER REFERENCES topic(id),
    captured_at     TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_gtd_date ON google_trends_discovery(discovery_date DESC);
CREATE INDEX idx_gtd_unresolved ON google_trends_discovery(topic_id) WHERE topic_id IS NULL;

CREATE TABLE youtube_discovery (
    id              SERIAL PRIMARY KEY,
    search_query    TEXT NOT NULL,
    video_id        TEXT NOT NULL,
    channel_id      TEXT,
    channel_title   TEXT,
    video_title     TEXT NOT NULL,
    publish_date    TIMESTAMPTZ,
    view_count      BIGINT,
    like_count      BIGINT,
    comment_count   BIGINT,
    category_id     TEXT,
    description     TEXT,
    tags            TEXT[] DEFAULT '{}',
    discovery_date  DATE NOT NULL,
    topic_id        INTEGER REFERENCES topic(id),
    captured_at     TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_ytd_date ON youtube_discovery(discovery_date DESC);
CREATE INDEX idx_ytd_video ON youtube_discovery(video_id);

CREATE TABLE reddit_community (
    id              SERIAL PRIMARY KEY,
    subreddit       TEXT UNIQUE NOT NULL,
    display_name    TEXT,
    description     TEXT,
    created_utc     TIMESTAMPTZ,
    topic_id        INTEGER REFERENCES topic(id),
    tracked         BOOLEAN DEFAULT TRUE,
    first_seen      TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE reddit_snapshot (
    id              SERIAL PRIMARY KEY,
    community_id    INTEGER REFERENCES reddit_community(id),
    subscribers     INTEGER,
    active_users    INTEGER,
    posts_24h       INTEGER,
    comments_24h    INTEGER,
    avg_post_score  NUMERIC,
    snapshot_date   DATE NOT NULL,
    captured_at     TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(community_id, snapshot_date)
);

CREATE INDEX idx_reddit_snap_date ON reddit_snapshot(snapshot_date DESC);

CREATE TABLE kindle_category (
    id              SERIAL PRIMARY KEY,
    amazon_node_id  TEXT UNIQUE NOT NULL,
    category_path   TEXT NOT NULL,
    category_name   TEXT NOT NULL,
    parent_path     TEXT,
    topic_id        INTEGER REFERENCES topic(id),
    tracked         BOOLEAN DEFAULT TRUE,
    first_seen      TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE kindle_book (
    id              SERIAL PRIMARY KEY,
    asin            TEXT UNIQUE NOT NULL,
    title           TEXT NOT NULL,
    author          TEXT,
    kindle_unlimited BOOLEAN DEFAULT FALSE,
    star_rating     NUMERIC,
    review_count    INTEGER,
    price           NUMERIC,
    note            TEXT,
    note_updated_at TIMESTAMPTZ,
    first_seen      TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE kindle_ranking (
    id              SERIAL PRIMARY KEY,
    book_id         INTEGER REFERENCES kindle_book(id),
    category_id     INTEGER REFERENCES kindle_category(id),
    rank_position   INTEGER NOT NULL,
    bsr             BIGINT,
    price           NUMERIC,
    snapshot_date   DATE NOT NULL,
    captured_at     TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(book_id, category_id, snapshot_date)
);

CREATE INDEX idx_kindle_rank_date ON kindle_ranking(snapshot_date DESC);
CREATE INDEX idx_kindle_rank_cat ON kindle_ranking(category_id, snapshot_date DESC);

CREATE TABLE kindle_bsr_alert (
    id              SERIAL PRIMARY KEY,
    book_id         INTEGER REFERENCES kindle_book(id),
    category_id     INTEGER REFERENCES kindle_category(id),
    asin            TEXT NOT NULL,
    alert_type      TEXT NOT NULL DEFAULT 'bsr_spike',
    spike_type      TEXT,
    bsr_current     BIGINT,
    bsr_7d_avg      NUMERIC,
    bsr_30d_avg     NUMERIC,
    bsr_improvement NUMERIC,
    price_current   NUMERIC,
    price_30d_avg   NUMERIC,
    is_likely_promo  BOOLEAN DEFAULT FALSE,
    topic_id        INTEGER REFERENCES topic(id),
    corroboration   JSONB DEFAULT '{}',
    detected_date   DATE NOT NULL,
    status          TEXT DEFAULT 'new',
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_bsr_alert_status ON kindle_bsr_alert(status);
CREATE INDEX idx_bsr_alert_date ON kindle_bsr_alert(detected_date DESC);
CREATE INDEX idx_bsr_alert_asin ON kindle_bsr_alert(asin);
CREATE UNIQUE INDEX uq_kindle_bsr_alert_dedup
    ON kindle_bsr_alert(book_id, category_id, asin, detected_date);

CREATE TABLE adaptation_signal (
    id              SERIAL PRIMARY KEY,
    topic_id        INTEGER REFERENCES topic(id),
    signal_type     TEXT NOT NULL,
    title           TEXT,
    network_or_platform TEXT,
    source_url      TEXT,
    source_name     TEXT,
    published_date  DATE,
    summary         TEXT,
    captured_at     TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE fandom_profile (
    id              SERIAL PRIMARY KEY,
    topic_id        INTEGER REFERENCES topic(id) UNIQUE,
    profile_json    JSONB NOT NULL,
    generated_at    TIMESTAMPTZ DEFAULT NOW(),
    model_used      TEXT,
    prompt_version  TEXT
);

CREATE TABLE pitch_export (
    id              SERIAL PRIMARY KEY,
    topic_id        INTEGER REFERENCES topic(id),
    export_json     JSONB NOT NULL,
    format          TEXT DEFAULT 'json',
    created_at      TIMESTAMPTZ DEFAULT NOW()
);
