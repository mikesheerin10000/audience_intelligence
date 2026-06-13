# ===========================================================================
# Audience Intelligence -- Task Runner
# ===========================================================================
# Run `just --list` to see local development commands. Advanced maintenance
# recipes are marked private so the handoff command list stays focused.
#
# Data flow overview:
#   1. kindle-scan    -> populates kindle_book + kindle_ranking (years of BSR history per book from Keepa)
#   2. kindle-detect  -> analyzes kindle_ranking, writes discovery_alert rows
#   3. pipeline       -> discovers topics from all sources, measures metrics, scores
#
# For a fresh local environment, run `just bootstrap-kindle` to seed enough
# Kindle data for the Inbox and Kindle pages.
# ===========================================================================

set dotenv-load := true
KINDLE_DEFAULT := env("KINDLE_BESTSELLER_LIMIT", "100")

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
[private]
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

# Bootstrap Kindle ranking data (requires KEEPA_API_KEY).
bootstrap-kindle top_n="50":
    #!/usr/bin/env bash
    set -euo pipefail
    echo "=== Step 1/2: Scanning tracked Kindle categories (top {{ top_n }} books each) ==="
    echo "Each book returns years of daily BSR history from Keepa."
    uv run python -m scripts.scan_kindle_categories --all --top-n {{ top_n }}
    echo ""
    echo "=== Step 2/2: Detecting BSR spikes from ranking history ==="
    uv run python -m scripts.detect_kindle_spikes --all --no-corroborate
    echo ""
    echo "Done. Kindle ranking data and spike alerts are now populated."
    echo "Run 'just api' and 'just frontend' to view the UI."

# ---------------------------------------------------------------------------
# Daily pipeline
# ---------------------------------------------------------------------------

# Run the daily discovery pipeline (discover + resolve + measure + score)
[private]
pipeline date="":
    uv run python -m jobs.daily_discovery {{ if date != "" { "--date " + date } else { "" } }}

# Quick pipeline: skip discovery, only re-measure + score topics that already have data
[private]
quick date="":
    uv run python -m jobs.daily_discovery --quick {{ if date != "" { "--date " + date } else { "" } }}

# ---------------------------------------------------------------------------
# Kindle pipeline -- category-level scanning and spike detection
# ---------------------------------------------------------------------------
# These write to kindle_book, kindle_ranking, and discovery_alert.
# This is the data that powers Kindle alerts and ranking views.

# Scan Kindle categories via Keepa into kindle_ranking (years of BSR history per book)
[private]
kindle-scan category_id="" top_n="{{ KINDLE_DEFAULT }}":
    uv run python -m scripts.scan_kindle_categories {{ if category_id != "" { "--category-id " + category_id } else { "--all" } }} --top-n {{ top_n }}

# Detect BSR spikes from kindle_ranking and store discovery_alert rows (no API calls)
[private]
kindle-detect category_id="" date="" corroborate="false":
    uv run python -m scripts.detect_kindle_spikes {{ if category_id != "" { "--category-id " + category_id } else { "--all" } }} {{ if date != "" { "--date " + date } else { "" } }} {{ if corroborate == "true" { "" } else { "--no-corroborate" } }}

# ---------------------------------------------------------------------------
# TikTok pipeline -- hashtag group scanning and spike detection
# ---------------------------------------------------------------------------
# Requires ENSEMBLEDATA_API_TOKEN.

# Scan all tracked TikTok hashtag groups + detect spikes
[private]
tiktok-scan:
    uv run python -m scripts.scan_tiktok_hashtags --all
    uv run python -m scripts.detect_tiktok_spikes --all

# Warm up a TikTok hashtag group with 30 days of historical data
[private]
tiktok-warmup group_id:
    uv run python -m scripts.backfill_tiktok --group-id {{ group_id }}

# Backfill TikTok keyword search activity
[private]
tiktok-keyword-backfill topic_id:
    uv run python -m scripts.backfill_tiktok_keywords --topic-id {{ topic_id }}

# ---------------------------------------------------------------------------
# Instagram pipeline -- hashtag group scanning and spike detection
# ---------------------------------------------------------------------------
# Requires ENSEMBLEDATA_API_TOKEN.

# Scan all tracked Instagram hashtag groups + detect spikes
[private]
instagram-scan:
    uv run python -m scripts.scan_instagram_hashtags --all
    uv run python -m scripts.detect_instagram_spikes --all

# ---------------------------------------------------------------------------
# Topic tools
# ---------------------------------------------------------------------------

# Resolve source identifiers for a topic using LLM + API validation
[private]
resolve topic_id:
    uv run python -m scripts.resolve_sources {{ topic_id }}

# Investigate a topic across all sources (backfill + score in one shot)
[private]
investigate topic_id:
    uv run python -m scripts.investigate {{ topic_id }}

# ---------------------------------------------------------------------------
# Digest (email/Slack notifications)
# ---------------------------------------------------------------------------

# Send the daily digest now (email + Slack if configured)
[private]
digest:
    uv run python -m scripts.send_digest

# Score pending alerts and assign triage status (high/medium/noise)
[private]
triage:
    uv run python -m engine.triage --score-pending

# Send Slack/email notifications for high-confidence alerts
[private]
notify:
    uv run python -m engine.triage --notify

# ---------------------------------------------------------------------------
# Dev tools
# ---------------------------------------------------------------------------

# Run tests
test:
    uv run pytest tests/ -v

# Run tests with coverage across runtime packages
[private]
test-cov:
    uv run pytest tests/ --cov=api --cov=engine --cov=jobs --cov=sources --cov-config=.coveragerc --cov-report=term-missing -v

# Run frontend tests with coverage
[private]
frontend-test-cov:
    cd frontend && npm run test:coverage

# Delete old data rows (dry run by default, pass --execute to actually delete)
[private]
cleanup days="365":
    uv run python -m scripts.retention_cleanup --days {{ days }}

# Delete old data rows (actually deletes)
[private]
cleanup-execute days="365":
    uv run python -m scripts.retention_cleanup --days {{ days }} --execute

# Validate that all corroboration source APIs respond
[private]
validate-corroboration:
    uv run python -m scripts.validate_corroboration

# Run ruff linter and formatter check
lint:
    uv run ruff check $(git ls-files '*.py')
    uv run ruff format --check $(git ls-files '*.py')

# Backfill Google Trends history for a topic
[private]
gt-backfill topic_id keywords:
    uv run python -m scripts.backfill_google_trends --topic-id {{ topic_id }} --keywords {{ keywords }} --rescore

# Backfill Reddit broader community mentions for a topic
[private]
reddit-backfill topic_name keywords subreddits:
    uv run python -m scripts.backfill_reddit_mentions --topic-name "{{ topic_name }}" --keywords {{ keywords }} --subreddits {{ subreddits }} --rescore

# Backfill Wikipedia page views (free, no auth needed)
[private]
wiki-backfill:
    uv run python -m scripts.backfill_wikipedia --all

# Backfill AO3 fanfiction counts
[private]
ao3-backfill:
    uv run python -m scripts.backfill_ao3 --all

# Backfill Goodreads review timeline
[private]
goodreads-backfill:
    uv run python -m scripts.backfill_goodreads --all

# Backfill Keepa BSR into signal_snapshot per topic
[private]
keepa-backfill topic_id="":
    uv run python -m scripts.backfill_keepa {{ if topic_id != "" { "--topic-id " + topic_id } else { "--all" } }}

# Backfill Tumblr tag activity
[private]
tumblr-backfill topic_id="":
    uv run python -m scripts.backfill_tumblr {{ if topic_id != "" { "--topic-id " + topic_id } else { "--all" } }}

# Backfill Bluesky post activity
[private]
bluesky-backfill topic_id="":
    uv run python -m scripts.backfill_bluesky {{ if topic_id != "" { "--topic-id " + topic_id } else { "--all" } }}

# Backfill Open Library reading stats
[private]
openlibrary-backfill topic_id="":
    uv run python -m scripts.backfill_openlibrary {{ if topic_id != "" { "--topic-id " + topic_id } else { "--all" } }}
