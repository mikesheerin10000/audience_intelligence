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

Entry point: `jobs/daily_discovery.py` (installed as the `fandom-radar` CLI).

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
