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

set dotenv-load := true
KINDLE_DEFAULT := {{ if env.KINDLE_BESTSELLER_LIMIT != "" { env.KINDLE_BESTSELLER_LIMIT } else { "100" } }}

# First-time setup: install deps, start Docker Postgres, load schema, seed data
setup:
    : "${DATABASE_URL:?DATABASE_URL is not set -- copy .env.example to .env and fill it in}"
    uv sync
    cd frontend && npm install
    docker compose up -d db
    sleep 3
    psql "$DATABASE_URL" < db/schema.sql
    just migrate
    uv run python3 -m scripts.seed_categories

# Apply pending migrations (tracked, idempotent, CONCURRENTLY-safe)
migrate:
    uv run python -m db.migrate

# Start the Postgres database
db:
    docker compose up -d db

# Replace local Docker Postgres with a fresh Railway production snapshot
sync-prod-db:
    docker compose up -d db
    uv run python -m scripts.sync_prod_db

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
# Kindle pipeline -- category-level scanning and spike detection
# ---------------------------------------------------------------------------
# These write to kindle_book, kindle_ranking, and discovery_alert.
# This is the data that powers the Scan page and Time Machine.

# Scan Kindle categories via Keepa into kindle_ranking (years of BSR history per book)
kindle-scan category_id="" top_n="{{ KINDLE_DEFAULT }}":
    uv run python -m scripts.scan_kindle_categories {{ if category_id != "" { "--category-id " + category_id } else { "--all" } }} --top-n {{ top_n }}

# Detect BSR spikes from kindle_ranking and store discovery_alert rows (no API calls)
kindle-detect category_id="" date="" corroborate="false":
    uv run python -m scripts.detect_kindle_spikes {{ if category_id != "" { "--category-id " + category_id } else { "--all" } }} {{ if date != "" { "--date " + date } else { "" } }} {{ if corroborate == "true" { "" } else { "--no-corroborate" } }}

# ---------------------------------------------------------------------------
# TikTok pipeline -- hashtag group scanning and spike detection
# ---------------------------------------------------------------------------
# Requires ENSEMBLEDATA_API_TOKEN.

# Scan all tracked TikTok hashtag groups + detect spikes
tiktok-scan:
    uv run python -m scripts.scan_tiktok_hashtags --all
    uv run python -m scripts.detect_tiktok_spikes --all

# Warm up a TikTok hashtag group with 30 days of historical data
tiktok-warmup group_id:
    uv run python -m scripts.backfill_tiktok --group-id {{ group_id }}

# Backfill TikTok keyword search activity
tiktok-keyword-backfill topic_id:
    uv run python -m scripts.backfill_tiktok_keywords --topic-id {{ topic_id }}

# ---------------------------------------------------------------------------
# Instagram pipeline -- hashtag group scanning and spike detection
# ---------------------------------------------------------------------------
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

# ---------------------------------------------------------------------------
# Digest (email/Slack notifications)
# ---------------------------------------------------------------------------

# Send the daily digest now (email + Slack if configured)
digest:
    uv run python -m scripts.send_digest

# Score pending alerts and assign triage status (high/medium/noise)
triage:
    uv run python -m engine.triage --score-pending

# Send Slack/email notifications for high-confidence alerts
notify:
    uv run python -m engine.triage --notify

# ---------------------------------------------------------------------------
# Dev tools
# ---------------------------------------------------------------------------

# Run tests
test:
    uv run pytest tests/ -v

# Run tests with coverage across runtime packages
test-cov:
    uv run pytest tests/ --cov=api --cov=engine --cov=jobs --cov=sources --cov-config=.coveragerc --cov-report=term-missing -v

# Run frontend tests with coverage
frontend-test-cov:
    cd frontend && npm run test:coverage

# Delete old data rows (dry run by default, pass --execute to actually delete)
cleanup days="365":
    uv run python -m scripts.retention_cleanup --days {{ days }}

# Delete old data rows (actually deletes)
cleanup-execute days="365":
    uv run python -m scripts.retention_cleanup --days {{ days }} --execute

# Validate that all corroboration source APIs respond
validate-corroboration:
    uv run python -m scripts.validate_corroboration

# Run ruff linter and formatter check
lint:
    uv run ruff check $(git ls-files '*.py')
    uv run ruff format --check $(git ls-files '*.py')

# ---------------------------------------------------------------------------
# Backtest-only commands (one-time use, kept for reference)
# ---------------------------------------------------------------------------
# These were used to backfill the 12 backtested topics. Not needed for
# production operation. Run from CLI if you need to reproduce backtests.

# Backfill Google Trends history for a topic
gt-backfill topic_id keywords:
    uv run python -m scripts.backfill_google_trends --topic-id {{ topic_id }} --keywords {{ keywords }} --rescore

# Backfill Reddit broader community mentions for a topic
reddit-backfill topic_name keywords subreddits:
    uv run python -m scripts.backfill_reddit_mentions --topic-name "{{ topic_name }}" --keywords {{ keywords }} --subreddits {{ subreddits }} --rescore

# Backfill Wikipedia page views (free, no auth needed)
wiki-backfill:
    uv run python -m scripts.backfill_wikipedia --all

# Backfill AO3 fanfiction counts
ao3-backfill:
    uv run python -m scripts.backfill_ao3 --all

# Backfill Goodreads review timeline
goodreads-backfill:
    uv run python -m scripts.backfill_goodreads --all

# Backfill Keepa BSR into signal_snapshot per topic
keepa-backfill topic_id="":
    uv run python -m scripts.backfill_keepa {{ if topic_id != "" { "--topic-id " + topic_id } else { "--all" } }}

# Backfill Tumblr tag activity
tumblr-backfill topic_id="":
    uv run python -m scripts.backfill_tumblr {{ if topic_id != "" { "--topic-id " + topic_id } else { "--all" } }}

# Backfill YouTube video counts
youtube-backfill:
    uv run python -m scripts.backfill_youtube --all

# Backfill Bluesky post activity
bluesky-backfill topic_id="":
    uv run python -m scripts.backfill_bluesky {{ if topic_id != "" { "--topic-id " + topic_id } else { "--all" } }}

# Backfill Open Library reading stats
openlibrary-backfill topic_id="":
    uv run python -m scripts.backfill_openlibrary {{ if topic_id != "" { "--topic-id " + topic_id } else { "--all" } }}

# Ingest Arctic Shift JSONL dumps (all backtest topics)
arctic-shift:
    uv run python -m scripts.ingest_arctic_shift --all

arctic-dedicated:
    uv run python -m scripts.ingest_arctic_shift --all --dedicated-only

arctic-broader:
    uv run python -m scripts.ingest_arctic_shift --all --broader-only

arctic-download curl_file out="":
    uv run python -m scripts.arctic_shift_download --curl-file {{ curl_file }} {{ if out != "" { "--out " + out } else { "" } }}

# Backtest BSR spike detection on a category
bsr-backtest category_id top_n="50":
    uv run python -m scripts.backtest_bsr_detection --category-id {{ category_id }} --top-n {{ top_n }}
