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

## Data Flow Diagrams

### System overview

```
Frontend (React + Vite)          FastAPI Backend              Background Jobs
========================         ==============              ===============
DailyBrief (Kindle scan)  ---->  /api/operations/kindle/scan ---> scan_kindle_categories
                                                                     |
                                                              detect_kindle_spikes
                                                                     |
                           <----  /api/alerts (unified)  <--- discovery_alert table

TikTokDiscovery (TikTok)  ---->  /api/operations/tiktok/scan ---> scan_tiktok_hashtags
                                                                     |
                                                              detect_tiktok_spikes
                                                                     |
                           <----  /api/alerts (unified)  <--- discovery_alert table

TopicDetail (per-topic)    ---->  /api/topics/{id}/metrics   <--- signal_snapshot table
                           ---->  /api/topics/{id}/setup     ---> resolve_sources + investigate
```

### Kindle: category selection through alert display

```
USER: Selects categories to track (Scan settings panel)
  |
  v
POST /api/kindle/categories/set-tracked { track_ids: [42], untrack_ids: [] }
  |
  WRITE: kindle_category SET tracked = TRUE WHERE id = 42
  |
  v
USER: Clicks "Run Kindle scan" (top_n=50, category=all)
  |
  v
POST /api/operations/kindle/scan { top_n: 50 }
  |
  Creates background job with TWO sequential commands:
  |
  |  STEP 1: scripts.scan_kindle_categories --all --top-n 50
  |  =========================================================
  |   READ:  kindle_category WHERE tracked = TRUE
  |   |
  |   For each tracked category:
  |     |
  |     CHECK: kindle_ranking -- any rows for today? Skip if yes.
  |     |
  |     CALL:  Keepa /bestsellers API --> list of ASINs
  |     |
  |     For each ASIN (batches of 20):
  |       |
  |       CALL:  Keepa /product API --> product data + full BSR history
  |       |
  |       WRITE: kindle_book (upsert by ASIN -- title, author, price, rating)
  |       |
  |       WRITE: kindle_ranking (today's rank + historical BSR from Keepa CSV)
  |       |
  |       For each subcategory in product.salesRanks:
  |         |
  |         CALL:  Keepa /category API --> resolve subcategory name
  |         |
  |         WRITE: kindle_category (auto-create if new)
  |         |
  |         WRITE: kindle_ranking (historical subcategory BSR)
  |
  |  STEP 2: scripts.detect_kindle_spikes --all --no-corroborate
  |  =============================================================
  |   READ:  kindle_category WHERE tracked = TRUE
  |   |
  |   For each category:
  |     |
  |     READ:  kindle_ranking (all books in this category, last 90 days)
  |     |
  |     For each book found:
  |       |
  |       READ:  kindle_ranking (ALL categories this book ranks in, 90 days)
  |       |
  |       For each (book, subcategory) pair:
  |         |
  |         COMPUTE: avg_7d = mean(BSR, last 7 days)
  |                  avg_30d = mean(BSR, last 30 days)
  |                  improvement = (avg_30d - avg_7d) / avg_30d
  |                  velocity_ratio = avg_30d / avg_7d
  |         |
  |         SPIKE if: improvement >= 0.50 AND velocity_ratio >= 1.5
  |                   (BSR is inverted: lower = better, so improvement
  |                    means the 7d avg is lower/better than 30d avg)
  |         |
  |         PROMO CHECK: price drop > 30% or price < $1.00
  |                      --> flag as is_likely_promo
  |       |
  |       DEDUPE: Keep best alert per book (highest improvement),
  |              attach list of all spiking_categories
  |       |
  |       WRITE: discovery_alert
  |              source="kindle", alert_type="bsr_spike",
  |              subject_type="book",
  |              source_ref={"book_id", "category_id", "asin"},
  |              details={"spike_type", "category_name", "price", ...}
  |
  v
Frontend polls GET /api/jobs/{job_id} until complete, then:
  |
  GET /api/alerts/counts --> badge numbers per status tab
  GET /api/alerts?status=new&sort=newest --> alert list
  |
  v
USER sees alert cards with BSR current vs 30d avg, improvement %
  |
  Expand card --> GET /api/kindle/bsr-timeline?book_id=X&category_id=Y
                  (renders inline BSR chart from kindle_ranking)
```

### TikTok: group setup through alert display

```
USER: Creates hashtag group (e.g. "Romance BookTok" with hashtags: romancebooks, romancebooktok)
  |
  v
POST /api/tiktok/groups { name: "Romance BookTok", hashtags: ["romancebooks", "romancebooktok"] }
  |
  WRITE: tiktok_hashtag_group
  |
  v
USER: Toggles group to "tracked"
  |
  PUT /api/tiktok/groups/{id} { tracked: true }
  |
  v
USER: Clicks "Scan TikTok" (or warmup first if < 14 days data)
  |
  v
POST /api/operations/tiktok/scan { group_id: null (all) }
  |
  CHECK: tiktok_hashtag_daily -- all tracked groups scanned today? Skip if yes.
  |
  Creates background job with TWO sequential commands:
  |
  |  STEP 1: scripts.scan_tiktok_hashtags --all
  |  ============================================
  |   READ:  tiktok_hashtag_group WHERE tracked = TRUE
  |   |
  |   For each group:
  |     |
  |     CHECK: tiktok_hashtag_daily -- any rows for today? Skip if yes.
  |     |
  |     For each hashtag in group:
  |       |
  |       CALL:  EnsembleData tiktok.full_hashtag_search(hashtag, days=7)
  |       |
  |       Deduplicate posts by {author_id}:{create_time}
  |       |
  |       aggregate_posts_by_date() --> per-day: post_count, avg_views,
  |                                     avg_likes, total_views, unique_creators
  |       |
  |       WRITE: tiktok_hashtag_daily (upsert per group/hashtag/date)
  |       |
  |       WRITE: tiktok_post (top 50 posts by views, upsert)
  |       |
  |       Sleep 1 second between hashtags
  |     |
  |     CALL:  OpenRouter claude-sonnet-4 (book extraction from post descriptions)
  |            Sends batches of 50 post descriptions, receives:
  |            [{"post_id": "...", "book_title": "...", "book_author": "..."}]
  |     |
  |     WRITE: tiktok_post (UPDATE book_title, book_author)
  |     |
  |     READ:  topic (fuzzy match book titles to existing topics)
  |     |
  |     WRITE: tiktok_book_mention (upsert, accumulates post_count + total_views)
  |     |
  |     If group has topic_id linked:
  |       |
  |       CALL:  EnsembleData tiktok.keyword_search(topic_name, period=7)
  |       |
  |       WRITE: tiktok_keyword_daily (upsert per topic/keyword/date)
  |
  |  STEP 2: scripts.detect_tiktok_spikes --all
  |  ============================================
  |   READ:  tiktok_hashtag_group WHERE tracked = TRUE
  |   |
  |   For each group:
  |     |
  |     READ:  tiktok_hashtag_daily (90 days, aggregated across all hashtags
  |            in the group: SUM(post_count), AVG(avg_views), AVG(avg_likes))
  |     |
  |     Skip if < 3 data points
  |     |
  |     For each metric in [post_count, avg_views, avg_likes]:
  |       |
  |       COMPUTE: avg_7d, avg_30d
  |                improvement = (avg_7d - avg_30d) / avg_30d
  |                velocity_ratio = avg_7d / avg_30d
  |       |
  |       SPIKE if: improvement >= 0.50 AND velocity_ratio >= 1.5
  |     |
  |     READ:  tiktok_post (top 5 by play_count in last 7 days)
  |     |
  |     WRITE: discovery_alert
  |            source="tiktok_group", alert_type="hashtag_spike",
  |            subject_type="hashtag_group",
  |            source_ref={"group_id": N},
  |            details={"top_posts": [...]}
  |
  v
Frontend polls job, then fetches unified alerts (same as Kindle)
```

### TikTok book spike detection (read-only endpoint + alert writer mode)

```
USER: Views "Spiking Books" section on TikTok page
  |
  v
GET /api/tiktok/books/spiking
  |
  Calls engine/tiktok_book_detector.detect_spiking_books(store_alerts=False):
  |
  READ:  tiktok_book_mention (all distinct book_title + book_author)
  |
  For each book:
    |
    READ:  tiktok_post WHERE book_title = X (last 90 days, grouped by post_date)
    |
    COMPUTE: same 7d vs 30d spike logic on post_count and total_views
             Also requires MIN_POSTS_7D >= 2 for post_count metric
    |
    If spiking:
      |
      READ:  tiktok_hashtag_group (which groups contain this book)
  |
  v
Returns list of spiking books for display

Daily detector path (writes alerts):
  scripts.detect_tiktok_spikes --all
    -> detect_spiking_books(store_alerts=True)
    -> WRITE discovery_alert
       source="tiktok_book", alert_type="book_mention_spike",
       subject_type="book",
       source_ref={"book_title": "...", "group_ids": [1, 3]}
```

### Promoting an alert to a topic

```
USER: Clicks "Promote" on an alert card (Kindle or TikTok)
  |
  v
POST /api/alerts/{id}/promote { auto_setup: true }
  |
  READ:  discovery_alert (get source, source_ref, subject_title)
  |
  STEP 1: Create topic
  |  engine/topic_resolver.create_topic(title, category="Books")
  |  --> generates slug, checks for existing topic by slug
  |  --> WRITE: topic (INSERT or return existing id)
  |
  STEP 2: Source-specific linking
  |
  |  If source = "kindle":
  |    WRITE: topic.source_config = {"keepa": {"asins": {"B00X": "Book Title"}}}
  |
  |  If source = "tiktok_group":
  |    WRITE: tiktok_hashtag_group SET topic_id = {new_topic_id}
  |    WRITE: topic.source_config = {"tiktok": {"group_ids": [N]}}
  |    WRITE: signal_snapshot (backfill from tiktok_hashtag_daily:
  |           posts_per_day, avg_views, unique_creators per day)
  |
  |  If source = "tiktok_book":
  |    WRITE: tiktok_book_mention SET topic_id = {new_topic_id}
  |    WRITE: tiktok_hashtag_group SET topic_id (for linked groups)
  |    WRITE: topic.source_config = {"tiktok": {"group_ids": [...]}}
  |    WRITE: signal_snapshot (backfill from tiktok_hashtag_daily)
  |
  STEP 3: Watchlist
  |  WRITE: topic_watchlist (is_active = TRUE)
  |
  STEP 4: Mark alert
  |  WRITE: discovery_alert SET status='promoted', topic_id = X
  |
  STEP 5: Auto-setup (if auto_setup=true)
  |  start_job([
  |    scripts.resolve_sources {topic_id},   <-- AI finds source identifiers
  |    scripts.investigate {topic_id}        <-- backfills all sources
  |  ])
  |
  v
Returns { topic_id, job_id }
  |
  v
Frontend navigates to /topics/{topic_id}?job_id={job_id}
```

### Resolve sources (AI-powered identifier discovery)

```
scripts.resolve_sources {topic_id}
  |
  READ:  topic (display_name, aliases, category, source_config)
  |
  CALL:  OpenRouter claude-sonnet-4
         System prompt: "Given this book title, suggest identifiers for each platform"
         Returns JSON: { reddit: ["r/sub1"], wikipedia: "Page_Title",
                        ao3: "Fandom Tag", goodreads: "12345", ... }
  |
  For each proposed identifier, VALIDATE against live API:
    |
    reddit:      GET reddit.com/r/{sub}/about.json --> if 200, accept
    wikipedia:   GET wikimedia summary endpoint --> if 200, accept
    ao3:         GET AO3 search with fandom tag --> if "N Found", accept
    goodreads:   GET goodreads book page --> if 200, accept
    tumblr:      GET tumblr tagged API --> if posts found, accept
    bluesky:     GET bsky feed search --> if results, accept
    openlibrary: GET openlibrary search --> if results, accept
    youtube:     Accepted without validation
    keepa:       Accepted without validation
  |
  WRITE: topic.source_config (merge validated identifiers)
  WRITE: reddit_community (link dedicated subreddits to topic_id)
```

### Investigate (backfill historical data from all sources)

```
scripts.investigate {topic_id}
  |
  READ:  topic.source_config (knows which identifiers to use per source)
  |
  Spawns backfill scripts as subprocesses:
  |
  |  backfill_google_trends   --> WRITE signal_snapshot (source="google_trends")
  |  backfill_reddit_mentions --> WRITE signal_snapshot (source="reddit")
  |  backfill_wikipedia       --> WRITE signal_snapshot (source="wikipedia")
  |  backfill_ao3             --> WRITE signal_snapshot (source="ao3")
  |  backfill_goodreads       --> WRITE signal_snapshot (source="goodreads")
  |  backfill_tumblr          --> WRITE signal_snapshot (source="tumblr")
  |  backfill_youtube         --> WRITE signal_snapshot (source="youtube")
  |  backfill_bluesky         --> WRITE signal_snapshot (source="bluesky")
  |  backfill_openlibrary     --> WRITE signal_snapshot (source="openlibrary")
  |  backfill_keepa           --> WRITE signal_snapshot (source="kindle")
  |
  Each writes rows: (topic_id, source, metric_name, snapshot_date, metric_value)
  |
  After all complete:
    compute_composite_score() --> WRITE topic_score
  |
  v
TopicDetail page fetches:
  GET /api/topics/{id}/metrics?days=90       --> signal_snapshot rows
  GET /api/topics/{id}/latest-signals        --> most recent per (source, metric)
  |
  Renders: 12 source metric cards + per-source time-series charts
           (Kindle, TikTok, Reddit, Google Trends, YouTube, Wikipedia,
            AO3, Goodreads, Tumblr, Amazon Reviews, Bluesky, Open Library)
```

### Spike detection math (shared across Kindle and TikTok)

Both detectors use the same thresholds:

```
Given a time series of daily values over 90 days:

  values_7d  = last 7 days of data
  values_30d = last 30 days of data

  avg_7d  = mean(values_7d)
  avg_30d = mean(values_30d)

  For BSR (lower is better):
    improvement = (avg_30d - avg_7d) / avg_30d     # how much better 7d is vs 30d
    velocity_ratio = avg_30d / avg_7d               # how much faster it's moving

  For TikTok metrics (higher is better):
    improvement = (avg_7d - avg_30d) / avg_30d      # how much higher 7d is vs 30d
    velocity_ratio = avg_7d / avg_30d

  SPIKE fires when:
    improvement    >= 0.50   (50% better/higher than baseline)
    velocity_ratio >= 1.50   (1.5x acceleration)

  Minimum data: 7 points (Kindle), 3 points (TikTok)

  Kindle promo filter:
    price_drop = (avg_old_price - current_price) / avg_old_price
    is_likely_promo = price_drop > 0.30 OR current_price < $1.00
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

## Frontend Pages

| Page | Path | Purpose |
|------|------|---------|
| **Kindle** | `/` | Kindle BSR spike alerts via unified `discovery_alert`. Select tracked categories, run scans, triage spikes. |
| **TikTok** | `/tiktok` | TikTok hashtag discovery. Spiking Books, Trending Books, hashtag group management, comment adaptation buzz analysis. |
| **Time Machine** | `/time-machine` | Pick a Kindle category + historical date. Replays spike detection as if it were that day, then investigate corroborating signals. |
| **Topic Detail** | `/topics/:id` | Deep dive into a single topic across all sources with charts and velocity scores. |
| **Backtests** | `/backtests` | Research view of 12 backtested topics with full signal history. |
| **Operations** | `/operations` | Job runner for backfills and pipeline tasks. |
| **Source Health** | `/source-health` | Data freshness and coverage across all sources. |

## Database tables

### Core tables

| Table | Purpose |
|-------|---------|
| `topic` | Central entity -- books, concepts, cultural properties |
| `signal_snapshot` | Time-series metrics: (topic_id, source, metric_name, date, value) |
| `topic_score` | Composite velocity scores per topic |
| `topic_watchlist` | User's tracked topics |
| `discovery_alert` | Unified alert inbox across all sources |

### Kindle tables

| Table | Purpose |
|-------|---------|
| `kindle_category` | Kindle Store categories (tracked flag for scan) |
| `kindle_book` | Book metadata by ASIN |
| `kindle_ranking` | BSR snapshots: (book_id, category_id, date, bsr, price) |

### TikTok tables

| Table | Purpose |
|-------|---------|
| `tiktok_hashtag_group` | User-defined hashtag bundles (name, hashtags[], tracked) |
| `tiktok_hashtag_daily` | Daily aggregates per (group, hashtag, date) |
| `tiktok_post` | Individual posts with book extraction results |
| `tiktok_book_mention` | Per-group book aggregates (post_count, total_views) |
| `tiktok_keyword_daily` | Keyword search metrics for linked topics |
| `tiktok_comment_signal` | Sentiment/intent signals from post comments |
| `tiktok_creator` | Top creator profiles |

### Legacy tables (deprecated, dual-written but no longer read by frontend)

| Table | Purpose |
|-------|---------|
| `kindle_bsr_alert` | Old Kindle alert table (replaced by `discovery_alert`; still dual-written by `bsr_detector.store_alert` for rollback safety) |
| `tiktok_spike_alert` | Old TikTok alert table (replaced by `discovery_alert`; still dual-written by tiktok detector) |

All frontend consumers and API routes now read exclusively from `discovery_alert`. Legacy alert endpoints (`/api/kindle/alerts/*`, `/api/tiktok/alerts/*`) have been removed. The dual-write in the detectors and the legacy tables themselves can be removed once parity is confirmed.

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

## Docker

```bash
docker compose up -d db    # start Postgres only
docker compose up          # start Postgres + API server
docker compose down        # stop (keeps data)
docker compose down -v     # stop and wipe database volume
```

## Verification

```bash
uv run ruff check .                        # Python linting
cd frontend && npx tsc --noEmit            # TypeScript type checking
```
