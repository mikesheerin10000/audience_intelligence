# Audience Intelligence

Cross-platform attention radar that detects content topics experiencing unusual growth across Google Trends, Reddit, and Kindle bestsellers. Built for TV development producers to identify pitchable fandom opportunities before they become mainstream.

## Quick Start

Prerequisites: Python 3.12+, Docker, [uv](https://docs.astral.sh/uv/), [just](https://github.com/casey/just)

```bash
cp .env.example .env   # fill in your API keys
just setup             # install deps, start Docker Postgres, load schema, seed data
just run               # start the dashboard
```

In a separate terminal, run the discovery pipeline:

```bash
just pipeline          # discover + score topics for today
```

## Commands

```
just setup             # first-time setup (install, Docker Postgres, schema, seed)
just run               # start Streamlit dashboard
just pipeline          # run daily discovery pipeline
just pipeline 2026-02-08  # run pipeline for a specific date
just test              # run tests
```

## Data Sources

Currently active:

| Source | How it works | Cost |
|--------|-------------|------|
| **Google Trends** | `pytrends` scrapes trending searches + rising queries across 15 categories | Free |
| **Reddit** | Public JSON endpoints (`/r/{sub}/about.json`, `/search.json`). No API key needed. Discovers subreddits via meta-subreddit scanning, post mentions, and topic-driven search. | Free |
| **Kindle** | Rainforest API fetches Amazon Kindle Store bestseller rankings for 30 tracked categories | Paid (1 credit per category per run) |

Available but disabled (commented out in `jobs/daily_discovery.py`):

| Source | Reason disabled |
|--------|----------------|
| YouTube | Requires YouTube Data API v3 key with quota |
| TikTok proxy | Uses pytrends as proxy -- low signal value |
| Trade press | RSS feed scraping -- not yet calibrated |

## API Keys

Copy `.env.example` to `.env` and fill in what you have. Only `DATABASE_URL` is required -- each source gracefully skips if its key is missing.

| Key | Source | Required |
|-----|--------|----------|
| `RAINFOREST_API_KEY` | Kindle bestseller data | No |
| `ANTHROPIC_API_KEY` | Claude for fandom profiling | No |

Google Trends and Reddit require no API keys.

## Architecture

```
Sources (3 active)    -->  Engine (scoring + profiling)  -->  Dashboard (Streamlit)
  google_trends              topic_resolver                     whats_popping
  reddit                     spike_detector                     topic_detail
  kindle                     cross_platform                     source_health
                             fandom_profiler                    settings
                             pitch_evidence
```

## How It Works

Audience Intelligence uses a two-phase pipeline:

1. **Discovery**: each source surfaces raw candidates (trending searches, subreddits, bestseller categories).
2. **Measurement + scoring**: the system measures metrics for resolved topics and computes a cross-platform velocity score.

### The daily pipeline (`just pipeline`)

Entry point: `jobs/daily_discovery.py`.

1. **Discover**
   - Google Trends: pulls daily trending searches (US) + rising queries across categories defined in `config/categories.py`.
   - Kindle: fetches bestseller rankings for tracked categories via Rainforest API. Category node IDs are Amazon Kindle Store Best Sellers IDs seeded by `scripts/seed_categories.py`.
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

To conserve Rainforest API credits, you can disable categories:
```sql
UPDATE kindle_category SET tracked = FALSE;
UPDATE kindle_category SET tracked = TRUE WHERE category_name IN ('Cozy Mystery', 'Baking');
```

### Reddit (no API key needed)

Reddit discovery uses public JSON endpoints instead of the official API (which now requires an approval process). It hits `reddit.com/r/{sub}/about.json` for metrics and `reddit.com/search.json` for topic-driven discovery. Rate limited to ~30 req/min with a 2-second delay between requests.

## Production Data Sources

The current setup uses free, unauthenticated endpoints for both Google Trends and Reddit. This works for development and small-scale monitoring but has reliability limits. Here's what to change for production.

### Reddit

**Problem:** Unauthenticated public JSON API is rate-limited to ~30 req/min, subject to blocking, and capped at ~1000 results per search query.

**Recommended changes:**

1. **Add OAuth credentials (immediate, free).** Register an app at [reddit.com/prefs/apps](https://www.reddit.com/prefs/apps), get a `client_id` and `client_secret`. This doubles the rate limit to 60 req/min and is the officially supported path. PRAW handles the OAuth flow:

   ```python
   reddit = praw.Reddit(client_id="...", client_secret="...", user_agent="audience-intelligence/1.0")
   ```

2. **Use Arctic Shift for historical backfills.** The Reddit search API caps at ~1000 results, which limits how far back you can go for active subreddits. [Arctic Shift](https://arctic-shift.photon-reddit.com/) maintains complete Reddit data archives. Download monthly dumps and filter locally instead of hitting the search API thousands of times. This eliminates the 1000-result cap entirely and removes rate limit pressure during backfills.

3. **Daily subscriber polling.** Reddit provides no historical subscriber counts. Add a daily cron job that polls `/r/{sub}/about.json` for each watched subreddit and stores the subscriber count. With OAuth (60 req/min), polling 2000 subs takes ~33 minutes -- fits easily in a daily job.

4. **Keep the search API for incremental daily monitoring.** For the daily pipeline (checking new mentions in the last 24h), the search API with OAuth is sufficient. Reserve Arctic Shift for historical data.

### Google Trends

**Problem:** `pytrends` uses an unofficial Google Trends API. Google aggressively rate-limits it -- 429 blocks are IP-level and persist for hours or days. A single backfill session can get you blocked.

**Recommended changes:**

1. **Use a managed Google Trends API service (most reliable).** [SerpApi](https://serpapi.com/google-trends-api), Zenserp, or ScaleSerp handle proxy rotation, CAPTCHA solving, and rate limiting on their side. You get a clean JSON API. SerpApi costs ~$50/month for 5,000 searches, more than enough for daily monitoring of 50+ topics.

2. **Residential proxy rotation (cheaper, more effort).** Services like Bright Data, Oxylabs, or SmartProxy rotate your outgoing IP per request. pytrends supports proxies natively:

   ```python
   pytrends = TrendReq(hl="en-US", tz=360, requests_args={"proxies": {"https": proxy_url}})
   ```

   Cost is ~$10-15/month. Works well but you still need to handle backoff and retry logic.

3. **Slow drip for daily monitoring.** If you only query 5-10 topics per day, spacing requests at 10-15 second intervals with exponential backoff on 429s often works without proxies. The problem is burst requests during backfills, not steady-state monitoring.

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
