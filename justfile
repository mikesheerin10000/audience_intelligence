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

# Run the FastAPI backend
api:
    docker compose up -d db
    uv run uvicorn api.app:app --reload --port 8000

# Run the Vite frontend (assumes npm install already ran in ./frontend)
frontend:
    cd frontend && npm run dev

# Install frontend dependencies
frontend-install:
    cd frontend && npm install

# Run the daily discovery pipeline
pipeline date="":
    uv run python -m jobs.daily_discovery {{ if date != "" { "--date " + date } else { "" } }}

# Quick pipeline: skip discovery, only re-measure + score topics that already have data
quick date="":
    uv run python -m jobs.daily_discovery --quick {{ if date != "" { "--date " + date } else { "" } }}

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

# Backfill Amazon BSR/reviews via Keepa API (requires KEEPA_API_KEY)
keepa-backfill topic_id="":
    uv run python -m scripts.backfill_keepa {{ if topic_id != "" { "--topic-id " + topic_id } else { "--all" } }}

# Backfill Tumblr tag activity (requires TUMBLR_API_KEY, free)
tumblr-backfill topic_id="":
    uv run python -m scripts.backfill_tumblr {{ if topic_id != "" { "--topic-id " + topic_id } else { "--all" } }}

# Backfill YouTube video counts (requires YOUTUBE_API_KEY)
youtube-backfill:
    uv run python -m scripts.backfill_youtube --all

# Scan Kindle bestseller categories via Keepa (requires KEEPA_API_KEY)
kindle-scan category_id="" top_n="50":
    uv run python -m scripts.scan_kindle_categories {{ if category_id != "" { "--category-id " + category_id } else { "--all" } }} --top-n {{ top_n }}

# Detect Kindle BSR spikes and write kindle_bsr_alert rows (uses existing kindle_ranking history)
kindle-detect category_id="" date="" corroborate="false":
    uv run python -m scripts.detect_kindle_spikes {{ if category_id != "" { "--category-id " + category_id } else { "--all" } }} {{ if date != "" { "--date " + date } else { "" } }} {{ if corroborate == "true" { "" } else { "--no-corroborate" } }}

# Backtest BSR spike detection on a category (requires KEEPA_API_KEY for ingest)
bsr-backtest category_id top_n="50":
    uv run python -m scripts.backtest_bsr_detection --category-id {{ category_id }} --top-n {{ top_n }}

# Resolve source identifiers for a topic using LLM + API validation
resolve topic_id:
    uv run python -m scripts.resolve_sources {{ topic_id }}

# Investigate a topic across all sources (backfill + score in one shot)
investigate topic_id:
    uv run python -m scripts.investigate {{ topic_id }}

# Run tests
test:
    uv run pytest tests/ -v
