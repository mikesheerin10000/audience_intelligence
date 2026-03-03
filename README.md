# Audience Intelligence

Cross-platform attention radar that detects content topics experiencing unusual growth across Google Trends, Reddit, Kindle bestsellers, and TikTok hashtags. Built for TV development producers to identify pitchable fandom opportunities before they become mainstream.

## Quick Start

Prerequisites: Python 3.12+, Node.js 18+, Docker, [uv](https://docs.astral.sh/uv/), [just](https://github.com/casey/just)

```bash
cp .env.example .env   # fill in your API keys
just setup             # install deps, start Docker Postgres, load schema, seed data
just bootstrap-demo    # scan Kindle categories via Keepa, detect spikes (requires KEEPA_API_KEY)
just api               # start FastAPI backend (http://localhost:8000)
just frontend          # start Vite dev server (http://localhost:5173)
```

After `bootstrap-demo` completes, the **Scan** page shows detected BSR spikes and the **Time Machine** page lets you replay historical spike detection at any past date.

## Commands

```
just setup               # first-time setup (install, Docker Postgres, schema, seed)
just bootstrap-demo      # scan Kindle + detect spikes (enough for Scan + Time Machine)
just bootstrap-demo 100  # same but scan top 100 books per category (more data, more tokens)
just api                 # start FastAPI backend (http://localhost:8000)
just frontend            # start Vite dev server (http://localhost:5173)
just pipeline            # run daily discovery pipeline
just pipeline 2026-02-08 # run pipeline for a specific date
just kindle-scan         # re-scan tracked Kindle categories via Keepa
just kindle-detect       # re-run spike detection on existing ranking data
just tiktok-scan         # scan tracked TikTok hashtag groups + detect spikes
just tiktok-warmup 1     # backfill 30 days of TikTok data for a hashtag group
just test                # run tests
```

## Data Sources

| Source | How it works | Cost |
|--------|-------------|------|
| **Google Trends** | `pytrends` scrapes trending searches + rising queries across 15 categories | Free |
| **Reddit** | Arctic Shift data dumps for historical data; public JSON API for daily discovery | Free |
| **Kindle / Amazon** | Keepa API fetches bestseller ASINs + product details (BSR history, ratings, KU status) | ~$66/month |
| **TikTok** | EnsembleData API fetches posts by hashtag, aggregates daily engagement metrics | ~$100/month |
| **Wikipedia** | Wikimedia REST API for daily page views (data from Jul 2015) | Free |
| **YouTube** | Data API v3 search.list for video counts | Free (10K units/day quota) |
| **AO3** | Works search endpoint with fandom tag + date filter | Free |
| **Goodreads** | Session-based scraping for review timelines | Free |
| **Tumblr** | API v2 for fandom tag post counts | Free |
| **Bluesky** | Public API for post activity | Free |
| **Open Library** | Reading stats API | Free |

## API Keys

Copy `.env.example` to `.env` and fill in what you have. Only `DATABASE_URL` is required -- each source gracefully skips if its key is missing.

| Key | Source | Required |
|-----|--------|----------|
| `KEEPA_API_KEY` | Kindle bestseller + BSR history | No |
| `ENSEMBLEDATA_API_TOKEN` | TikTok hashtag discovery | No |
| `YOUTUBE_API_KEY` | YouTube video discovery | No |
| `OPENROUTER_API_KEY` | LLM for source resolution | No |
| `SERPAPI_KEY` | Google Trends via SerpApi (reliable fallback) | No |
| `TUMBLR_API_KEY` | Tumblr fandom tag activity | No |

Google Trends (via pytrends), Reddit, Wikipedia, AO3, Goodreads, Bluesky, and Open Library require no API keys.

## Architecture

```
Sources (11 active)   -->  Engine (scoring + detection)  -->  Frontend (React + Vite)
  google_trends              topic_resolver                   Scan (DailyBrief):
  reddit                     spike_detector                     Kindle BSR spike alerts
  kindle                     cross_platform                   TikTok Discovery:
  tiktok                     bsr_detector                       Spiking Books (7d vs 30d)
  wikipedia                  tiktok_detector                    Trending Books (leaderboard)
  youtube                    tiktok_book_detector               Hashtag engagement spikes
  ao3                        comment_analyzer                   Adaptation buzz analysis
  goodreads                  fandom_profiler                  Time Machine:
  tumblr                     pitch_evidence                     Historical discovery replay
  bluesky                                                    Investigate:
  openlibrary                                                   TopicDetail (multi-source)
                                                              Admin:
                                                                Operations, SourceHealth,
                                                                Backtests
```

## Frontend Pages

| Page | Path | Purpose |
|------|------|---------|
| **Scan** | `/` | Live Kindle BSR spike alerts. Select tracked categories, run scans, triage spikes. |
| **TikTok** | `/tiktok` | TikTok hashtag discovery. Spiking Books (7d vs 30d spike detection), Trending Books (all-time leaderboard), hashtag group management, engagement spike alerts, comment adaptation buzz analysis. |
| **Time Machine** | `/time-machine` | Pick a Kindle category + historical date. Replays spike detection as if it were that day, then investigate corroborating signals. |
| **Topic Detail** | `/topics/:id` | Deep dive into a single topic across all sources with charts and velocity scores. |
| **Backtests** | `/backtests` | Research view of 12 backtested topics with full signal history. |
| **Operations** | `/operations` | Job runner for backfills and pipeline tasks. |
| **Source Health** | `/source-health` | Data freshness and coverage across all sources. |

## How It Works

Audience Intelligence uses a two-phase pipeline:

1. **Discovery**: each source surfaces raw candidates (trending searches, subreddits, bestseller categories, trending hashtags).
2. **Measurement + scoring**: the system measures metrics for resolved topics and computes a cross-platform velocity score.

### The daily pipeline (`just pipeline`)

Entry point: `jobs/daily_discovery.py`.

1. **Discover**
   - Google Trends: pulls daily trending searches (US) + rising queries across categories defined in `config/categories.py`.
   - Kindle: fetches bestseller ASINs via Keepa `/bestsellers`, then batch-fetches product details (title, author, BSR, ratings, KU status) via Keepa `/product`. Category node IDs are Amazon Kindle Store Best Sellers IDs seeded by `scripts/seed_categories.py`.
   - Reddit: scans 20 meta-subreddits for hot posts, extracts mentioned subreddits, and searches Reddit for active topics from the DB (including Kindle-discovered topics).

2. **Resolve discoveries into topics**
   - `engine/topic_resolver.py` maps raw discoveries into canonical `topic` rows via exact, slug, and fuzzy matching (RapidFuzz).
   - New candidates become topics with `status='watching'`. Topics seen on 2+ sources get promoted to `status='active'`.

3. **Measure**
   - Each source's `measure()` method emits `MetricResult`s stored in `signal_snapshot` (one row per metric per day).

4. **Score**
   - `engine/spike_detector.py` converts metric history into velocity scores (7d vs 30d/90d growth, acceleration, breakout detection).
   - `engine/cross_platform.py` combines per-source velocities into a composite score weighted by `config/scoring_weights.py`.

### Kindle data pipeline

The Kindle data lives in two separate systems that serve different purposes:

**Category-level data** (powers Scan + Time Machine):
```
kindle-scan  -->  kindle_book + kindle_ranking  -->  kindle-detect  -->  kindle_bsr_alert
```
- `just kindle-scan` calls Keepa's bestseller + product APIs for tracked categories.
- Each product response includes **years of daily BSR history**, so a single scan backfills the full timeline automatically.
- `just kindle-detect` analyzes `kindle_ranking` to find BSR spikes and writes `kindle_bsr_alert` rows.
- The Time Machine reads `kindle_ranking` directly and runs spike detection on-the-fly for any historical date.

**Topic-level data** (powers Backtests page + scoring):
```
keepa-backfill  -->  signal_snapshot (source='kindle', metric='bsr_{asin}')
```
- `just keepa-backfill` fetches Keepa data for specific ASINs and stores it in `signal_snapshot` alongside other source metrics.
- Used for cross-platform scoring where Kindle BSR is one signal among many.

### TikTok data pipeline

Monitors TikTok hashtag groups for engagement spikes using the EnsembleData API:

```
tiktok-scan  -->  tiktok_hashtag_daily  -->  tiktok_spike_alert
             -->  tiktok_post           -->  tiktok_book_mention  -->  spiking books detection
             -->  tiktok_comment_signal (optional --comments flag)
```

1. Define hashtag groups from the TikTok Discovery page (e.g., "BookTok" = booktok, booktokrecommendations, romancebooktok).
2. `just tiktok-scan` fetches recent posts per hashtag via EnsembleData's `full_hashtag_search`, aggregates daily metrics (post count, views, likes, shares, comments, unique creators), and deduplicates posts across hashtags in the same group.
3. Spike detection compares the 7-day avg against the 30-day avg for post_count, avg_views, and avg_likes. A spike requires 50%+ improvement and a 1.5x velocity ratio (same thresholds as Kindle, but higher = better instead of lower = better).
4. `just tiktok-warmup <group_id>` backfills 30 days of history for a new group (EnsembleData caps at 30 days max).
5. Scan protection: hitting "Scan TikTok" when all groups have already been scanned today returns immediately without spawning a new job. A "Force Re-scan" button overrides this.

**Book discovery features:**

The TikTok Discovery page surfaces books mentioned in TikTok posts via two complementary views:

- **Spiking Books**: Uses the same 7d-vs-30d spike detection as hashtag group alerts (`engine/tiktok_book_detector.py`). A book appears here only when its recent post count or view count is 50%+ above its 30-day baseline -- this detects *change*, not popularity. Empty until enough daily post history accumulates.
- **Trending Books (All Groups)**: A cumulative leaderboard aggregating `tiktok_book_mention` across all groups, ranked by velocity (total views / days since first seen) or recency. This shows which books have the most TikTok traction overall, regardless of whether activity is accelerating.

Both views include quick-investigation links (Google, Amazon, Goodreads) on every book row. The book detail panel also shows these links plus adaptation buzz scores when comment analysis data is available.

**Comment analysis / adaptation buzz:**

The `--comments` flag on the scan script fetches TikTok comments for the top 5 book-mentioning posts per group (via EnsembleData's `post_comments` endpoint) and runs keyword-based analysis (`engine/comment_analyzer.py`) to detect adaptation-related chatter ("movie", "Netflix", "who would play", "HBO", etc.). Results are stored in `tiktok_comment_signal` and displayed as a buzz percentage in the book detail panel.

```bash
uv run python -m scripts.scan_tiktok_hashtags --all --comments
```

**EnsembleData costs:**
- $100/month for 1,500 units/day
- Groups already fetched today are skipped to avoid duplicate API calls
- Comment fetching is opt-in (`--comments`) and limited to 5 posts per group to control costs

### BSR spike detection

The `engine/bsr_detector.py` module detects organic BSR spikes in Kindle subcategories. For each book with ranking history, it compares the 7-day avg BSR against the 30-day avg. A spike requires 50%+ improvement (lower BSR = better sales) and a 1.5x velocity ratio. Price history is checked to classify spikes as "organic" (genuine interest) vs "promo" (price drop or deal).

The backtest script (`scripts/backtest_bsr_detection.py`) ingests a category's top books via Keepa (which returns full BSR history going back years), then walks through time in weekly steps running the detector retroactively. Results are compared against known adaptation dates to validate detection lead time.

### Kindle category setup

The Kindle source tracks Amazon Kindle Store Best Sellers categories. Node IDs come from Amazon's bestseller pages (e.g. `amazon.com/best-sellers-kindle-store/zgbs/digital-text/{node_id}`). The seed script (`scripts/seed_categories.py`) populates 30 categories across romance, mystery/thriller, cooking, home/lifestyle, self-help, humor, science, and sports.

Categories can be tracked/untracked from the Scan page settings panel in the UI, or via SQL:
```sql
UPDATE kindle_category SET tracked = FALSE;
UPDATE kindle_category SET tracked = TRUE WHERE category_name IN ('Cozy Mystery', 'Baking');
```

### Reddit

Historical Reddit data comes from [Arctic Shift](https://arctic-shift.photon-reddit.com/) data dumps, which provide complete post/comment archives with no API caps. The daily pipeline uses public JSON endpoints (`/r/{sub}/about.json`, `/search.json`) for incremental discovery. No API key needed for either approach.

## Deploying to a Fresh Environment (Railway, Render, etc.)

On a fresh deploy with an empty database:

```bash
# 1. Set up the database schema and seed categories
just setup

# 2. Bootstrap Kindle data (requires KEEPA_API_KEY)
#    This is the key step -- each Keepa product API call returns years of
#    daily BSR history, so one scan gives you full historical coverage.
just bootstrap-demo        # scans top 50 books per tracked category
just bootstrap-demo 100    # or top 100 for more coverage

# 3. (Optional) Set up TikTok monitoring (requires ENSEMBLEDATA_API_TOKEN)
#    Create hashtag groups via the TikTok Discovery page, then:
just tiktok-warmup 1       # backfill 30 days for group ID 1

# 4. (Optional) Backfill other sources for existing topics
just wiki-backfill         # free, no API key
just ao3-backfill          # free, slow (~5s per request)
just goodreads-backfill    # free, slow (~2.5s per page)
just keepa-backfill        # per-topic BSR into signal_snapshot
just youtube-backfill      # requires YOUTUBE_API_KEY
just tumblr-backfill       # requires TUMBLR_API_KEY
just bluesky-backfill      # free, no API key
just openlibrary-backfill  # free, no API key
```

**What `bootstrap-demo` does:**
1. Scans all tracked Kindle categories via Keepa (`kindle-scan --all`). Each book's product response includes its full BSR + price history, stored in `kindle_ranking`. Cost: ~1 Keepa token per book.
2. Runs spike detection on the ranking data (`kindle-detect --all --no-corroborate`), populating `kindle_bsr_alert`.

After this, the Scan page shows detected spikes and the Time Machine can replay spike detection at any date covered by the ranking history (typically back to 2018+ for popular categories).

**Keepa token costs:**
- Bestseller list lookup: 0 tokens
- Product detail (with history): 1 token per ASIN
- Default scan (2 categories * 50 books): ~100 tokens
- Full scan (30 categories * 100 books): ~3,000 tokens
- Monthly plan ($15): 150,000 tokens

## Database

PostgreSQL, run via Docker Compose with a persistent volume (`pgdata`). Schema lives in `db/schema.sql` and auto-loads on first container start via `docker-entrypoint-initdb.d`.

Core tables:
- `topic` -- canonical entities with slug, display name, aliases, status
- `signal_snapshot` -- normalized metrics from all sources (per topic)
- `topic_score` -- daily composite scores with per-source velocities
- `topic_watchlist` -- which topics are actively monitored
- `google_trends_discovery` -- raw Google Trends findings
- `kindle_category` -- Amazon bestseller categories with node IDs
- `kindle_book` -- books discovered via Keepa
- `kindle_ranking` -- daily BSR + price per book per category (years of history from Keepa)
- `kindle_bsr_alert` -- detected BSR spikes with improvement metrics
- `tiktok_hashtag_group` -- named groups of related TikTok hashtags
- `tiktok_hashtag_daily` -- daily aggregate metrics per hashtag per group
- `tiktok_spike_alert` -- detected TikTok engagement spikes
- `tiktok_comment_signal` -- per-post comment analysis (adaptation buzz score, keywords, samples)
- `reddit_community`, `reddit_snapshot` -- Reddit community tracking
- `adaptation_signal` -- known adaptation announcements (for backtest validation)

## Docker

```bash
docker compose up -d db    # start Postgres only
docker compose up          # start Postgres + API server
docker compose down        # stop (keeps data)
docker compose down -v     # stop and wipe database volume
```
