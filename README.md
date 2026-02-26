# Audience Intelligence

Cross-platform attention radar that detects content topics experiencing unusual growth across Google Trends, Reddit, and Kindle bestsellers. Built for TV development producers to identify pitchable fandom opportunities before they become mainstream.

## Quick Start

Prerequisites: Python 3.12+, Docker, [uv](https://docs.astral.sh/uv/), [just](https://github.com/casey/just)

```bash
cp .env.example .env   # fill in your API keys
just setup             # install deps, start Docker Postgres, load schema, seed data
just run               # start the dashboard
```

To run the new React frontend:

```bash
just api               # start FastAPI backend (http://localhost:8000)
just frontend-install  # install frontend deps (one-time)
just frontend          # start Vite dev server (http://localhost:5173)
```

In a separate terminal, run the discovery pipeline:

```bash
just pipeline          # discover + score topics for today
```

## Commands

```
just setup             # first-time setup (install, Docker Postgres, schema, seed)
just run               # start Streamlit dashboard
just api               # start FastAPI backend for the new frontend
just frontend          # start Vite dev server (React frontend)
just pipeline          # run daily discovery pipeline
just pipeline 2026-02-08  # run pipeline for a specific date
just test              # run tests
```

## Data Sources

| Source | How it works | Cost |
|--------|-------------|------|
| **Google Trends** | `pytrends` scrapes trending searches + rising queries across 15 categories | Free |
| **Reddit** | Arctic Shift data dumps for historical data; public JSON API for daily discovery. No API key needed. | Free |
| **Kindle / Amazon** | Keepa API fetches bestseller ASINs + product details (BSR history, ratings, KU status) | ~$66/month |
| **Wikipedia** | Wikimedia REST API for daily page views (data from Jul 2015) | Free |
| **YouTube** | Data API v3 search.list for video counts | Free (10K units/day quota) |
| **AO3** | Works search endpoint with fandom tag + date filter | Free |
| **Goodreads** | Session-based scraping for review timelines | Free |
| **Tumblr** | API v2 for fandom tag post counts | Free |

## API Keys

Copy `.env.example` to `.env` and fill in what you have. Only `DATABASE_URL` is required -- each source gracefully skips if its key is missing.

| Key | Source | Required |
|-----|--------|----------|
| `KEEPA_API_KEY` | Kindle bestseller + BSR history | No |
| `YOUTUBE_API_KEY` | YouTube video discovery | No |
| `ANTHROPIC_API_KEY` | Claude for fandom profiling | No |
| `SERPAPI_KEY` | Google Trends via SerpApi (reliable fallback) | No |
| `TUMBLR_API_KEY` | Tumblr fandom tag activity | No |

Google Trends (via pytrends), Reddit, Wikipedia, AO3, and Goodreads require no API keys.

## Architecture

```
Sources (8 active)    -->  Engine (scoring + detection)  -->  Dashboard (Streamlit)
  google_trends              topic_resolver                   Discover:
  reddit                     spike_detector                     kindle_discovery
  kindle                     cross_platform                     kindle_discovery
  wikipedia                  bsr_detector                     Analyze:
  youtube                    fandom_profiler                    topic_detail
  ao3                        pitch_evidence                     backtests
  goodreads                                                   Admin:
  tumblr                                                        source_health
                                                                settings
```

## How It Works

Audience Intelligence uses a two-phase pipeline:

1. **Discovery**: each source surfaces raw candidates (trending searches, subreddits, bestseller categories).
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

### Kindle category setup

The Kindle source tracks Amazon Kindle Store Best Sellers categories. Node IDs come from Amazon's bestseller pages (e.g. `amazon.com/best-sellers-kindle-store/zgbs/digital-text/{node_id}`). The seed script (`scripts/seed_categories.py`) populates 30 categories across romance, mystery/thriller, cooking, home/lifestyle, self-help, humor, science, and sports.

To limit which categories are scanned:
```sql
UPDATE kindle_category SET tracked = FALSE;
UPDATE kindle_category SET tracked = TRUE WHERE category_name IN ('Cozy Mystery', 'Baking');
```

### BSR spike detection

The `engine/bsr_detector.py` module detects organic BSR spikes in Kindle subcategories. For each book with ranking history, it compares the 7-day avg BSR against the 30-day avg. A spike requires 50%+ improvement (lower BSR = better sales) and a 1.5x velocity ratio. Price history is checked to classify spikes as "organic" (genuine interest) vs "promo" (price drop or deal).

The backtest script (`scripts/backtest_bsr_detection.py`) ingests a category's top books via Keepa (which returns full BSR history going back years), then walks through time in weekly steps running the detector retroactively. Results are compared against known adaptation dates to validate detection lead time.

### Reddit

Historical Reddit data comes from [Arctic Shift](https://arctic-shift.photon-reddit.com/) data dumps, which provide complete post/comment archives with no API caps. The daily pipeline uses public JSON endpoints (`/r/{sub}/about.json`, `/search.json`) for incremental discovery. No API key needed for either approach.

## Database

PostgreSQL, run via Docker Compose with a persistent volume (`pgdata`). Schema lives in `db/schema.sql` and auto-loads on first container start via `docker-entrypoint-initdb.d`.

Core tables:
- `topic` -- canonical entities with slug, display name, aliases, status
- `signal_snapshot` -- normalized metrics from all sources
- `topic_score` -- daily composite scores with per-source velocities
- `google_trends_discovery` -- raw Google Trends findings
- `kindle_category`, `kindle_book`, `kindle_ranking` -- Kindle bestseller data
- `reddit_community`, `reddit_snapshot` -- Reddit community tracking

## Docker

```bash
docker compose up -d db    # start Postgres only
docker compose up          # start Postgres + dashboard
docker compose down        # stop (keeps data)
docker compose down -v     # stop and wipe database volume
```
