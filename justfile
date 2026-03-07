# ===========================================================================
# Audience Intelligence -- Task Runner
# ===========================================================================
# Run `just --list` to see all available commands.
#
# Data flow overview:
#   1. kindle-scan    -> populates kindle_book + kindle_ranking (years of BSR history per book from Keepa)
#   2. kindle-detect  -> analyzes kindle_ranking, writes discovery_alert rows
#   3. pipeline       -> discovers topics from all sources, measures metrics, scores
#
# For a fresh deploy, run `just bootstrap-demo` to get enough data for the
# Scan page and Time Machine to work. See README.md for details.
# ===========================================================================

# First-time setup: install deps, start Docker Postgres, load schema, seed data
setup:
    uv sync
    cd frontend && npm install
    docker compose up -d db
    sleep 3
    psql postgresql://fandom:fandom@localhost:5432/fandom_radar < db/schema.sql
    just migrate
    uv run python3 -m scripts.seed_categories

# Apply all pending migrations (idempotent)
migrate:
    #!/usr/bin/env bash
    set -euo pipefail
    for f in db/migrations/*.sql; do
        echo "Applying $f ..."
        psql postgresql://fandom:fandom@localhost:5432/fandom_radar < "$f"
    done
    echo "All migrations applied."

# Start the Postgres database
db:
    docker compose up -d db

# Run the FastAPI backend (applies pending migrations first)
api:
    docker compose up -d db
    just migrate
    uv run uvicorn api.app:app --reload --port 8000

# Run the Vite frontend (assumes npm install already ran in ./frontend)
frontend:
    cd frontend && npm run dev

# Install frontend dependencies
frontend-install:
    cd frontend && npm install

# Bootstrap Scan + Time Machine data (requires KEEPA_API_KEY). See README.
bootstrap-demo top_n="50":
    #!/usr/bin/env bash
    set -euo pipefail
    echo "=== Step 1/2: Scanning tracked Kindle categories (top {{ top_n }} books each) ==="
    echo "Each book returns years of daily BSR history from Keepa."
    uv run python -m scripts.scan_kindle_categories --all --top-n {{ top_n }}
    echo ""
    echo "=== Step 2/2: Detecting BSR spikes from ranking history ==="
    uv run python -m scripts.detect_kindle_spikes --all --no-corroborate
    echo ""
    echo "Done. The Scan page and Time Machine are now populated."
    echo "Run 'just api' and 'just frontend' to view the UI."

# ---------------------------------------------------------------------------
# Daily pipeline
# ---------------------------------------------------------------------------

# Run the daily discovery pipeline (discover + resolve + measure + score)
pipeline date="":
    uv run python -m jobs.daily_discovery {{ if date != "" { "--date " + date } else { "" } }}

# Quick pipeline: skip discovery, only re-measure + score topics that already have data
quick date="":
    uv run python -m jobs.daily_discovery --quick {{ if date != "" { "--date " + date } else { "" } }}

# ---------------------------------------------------------------------------
# Source backfills -- populate signal_snapshot with historical data per topic
# ---------------------------------------------------------------------------
# These write to signal_snapshot (topic-level metrics used for scoring).
# Each source can be run independently. Most are free except Keepa + YouTube.

# Backfill Google Trends history for a topic (single pytrends call extracts ~90 daily values)
gt-backfill topic_id keywords:
    uv run python -m scripts.backfill_google_trends --topic-id {{ topic_id }} --keywords {{ keywords }} --rescore

# Backfill Reddit broader community mentions for a topic
reddit-backfill topic_name keywords subreddits:
    uv run python -m scripts.backfill_reddit_mentions --topic-name "{{ topic_name }}" --keywords {{ keywords }} --subreddits {{ subreddits }} --rescore
# just reddit-backfill "Heated Rivalry" '"heated rivalry" "rachel reid"' 'RomanceBooks MM_RomanceBooks'

# Ingest Arctic Shift JSONL dumps (all backtest topics, dedicated + broader)
arctic-shift:
    uv run python -m scripts.ingest_arctic_shift --all

# Ingest only dedicated subs or only broader mention subs
arctic-dedicated:
    uv run python -m scripts.ingest_arctic_shift --all --dedicated-only

arctic-broader:
    uv run python -m scripts.ingest_arctic_shift --all --broader-only

arctic-download curl_file out="":
    uv run python -m scripts.arctic_shift_download --curl-file {{ curl_file }} {{ if out != "" { "--out " + out } else { "" } }}

# Backfill Wikipedia page views (free, no auth needed)
wiki-backfill:
    uv run python -m scripts.backfill_wikipedia --all

# Backfill AO3 fanfiction counts (scrapes monthly, ~5s between requests)
ao3-backfill:
    uv run python -m scripts.backfill_ao3 --all

# Backfill Goodreads review timeline (scrapes review dates, ~2.5s between pages)
goodreads-backfill:
    uv run python -m scripts.backfill_goodreads --all

# Backfill Keepa BSR into signal_snapshot per topic (NOT kindle_ranking; see kindle-scan)
keepa-backfill topic_id="":
    uv run python -m scripts.backfill_keepa {{ if topic_id != "" { "--topic-id " + topic_id } else { "--all" } }}

# Backfill Tumblr tag activity (requires TUMBLR_API_KEY, free)
tumblr-backfill topic_id="":
    uv run python -m scripts.backfill_tumblr {{ if topic_id != "" { "--topic-id " + topic_id } else { "--all" } }}

# Backfill YouTube video counts (requires YOUTUBE_API_KEY)
youtube-backfill:
    uv run python -m scripts.backfill_youtube --all

# Backfill Bluesky post activity (free, no auth needed)
bluesky-backfill topic_id="":
    uv run python -m scripts.backfill_bluesky {{ if topic_id != "" { "--topic-id " + topic_id } else { "--all" } }}

# Backfill Open Library reading stats (free, no auth needed)
openlibrary-backfill topic_id="":
    uv run python -m scripts.backfill_openlibrary {{ if topic_id != "" { "--topic-id " + topic_id } else { "--all" } }}

# ---------------------------------------------------------------------------
# Kindle pipeline -- category-level scanning and spike detection
# ---------------------------------------------------------------------------
# These write to kindle_book, kindle_ranking, and discovery_alert.
# This is the data that powers the Scan page and Time Machine.

# Scan Kindle categories via Keepa into kindle_ranking (years of BSR history per book)
kindle-scan category_id="" top_n="50":
    uv run python -m scripts.scan_kindle_categories {{ if category_id != "" { "--category-id " + category_id } else { "--all" } }} --top-n {{ top_n }}

# Detect BSR spikes from kindle_ranking and store discovery_alert rows (no API calls)
kindle-detect category_id="" date="" corroborate="false":
    uv run python -m scripts.detect_kindle_spikes {{ if category_id != "" { "--category-id " + category_id } else { "--all" } }} {{ if date != "" { "--date " + date } else { "" } }} {{ if corroborate == "true" { "" } else { "--no-corroborate" } }}

# Backtest BSR spike detection on a category (requires KEEPA_API_KEY for ingest)
bsr-backtest category_id top_n="50":
    uv run python -m scripts.backtest_bsr_detection --category-id {{ category_id }} --top-n {{ top_n }}

# Backfill TikTok keyword search activity (requires ENSEMBLEDATA_API_TOKEN)
tiktok-keyword-backfill topic_id:
    uv run python -m scripts.backfill_tiktok_keywords --topic-id {{ topic_id }}

# ---------------------------------------------------------------------------
# TikTok pipeline -- hashtag group scanning and spike detection
# ---------------------------------------------------------------------------
# These write to tiktok_hashtag_daily and discovery_alert.
# Requires ENSEMBLEDATA_API_TOKEN.

# Scan all tracked TikTok hashtag groups + detect spikes
tiktok-scan:
    uv run python -m scripts.scan_tiktok_hashtags --all
    uv run python -m scripts.detect_tiktok_spikes --all

# Warm up a TikTok hashtag group with 30 days of historical data
tiktok-warmup group_id:
    uv run python -m scripts.backfill_tiktok --group-id {{ group_id }}

# ---------------------------------------------------------------------------
# Instagram pipeline -- hashtag group scanning and spike detection
# ---------------------------------------------------------------------------
# These write to instagram_hashtag_daily and discovery_alert.
# Requires ENSEMBLEDATA_API_TOKEN.

# Scan all tracked Instagram hashtag groups + detect spikes
instagram-scan:
    uv run python -m scripts.scan_instagram_hashtags --all
    uv run python -m scripts.detect_instagram_spikes --all

# ---------------------------------------------------------------------------
# Topic tools
# ---------------------------------------------------------------------------

# Resolve source identifiers for a topic using LLM + API validation
resolve topic_id:
    uv run python -m scripts.resolve_sources {{ topic_id }}

# Investigate a topic across all sources (backfill + score in one shot)
investigate topic_id:
    uv run python -m scripts.investigate {{ topic_id }}

# Run tests
test:
    uv run pytest tests/ -v

# Run ruff linter and formatter check
lint:
    uv run ruff check $(git ls-files '*.py')
    uv run ruff format --check $(git ls-files '*.py')
