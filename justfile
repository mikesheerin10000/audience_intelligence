# First-time setup: install deps, start Docker Postgres, load schema, seed data
setup:
    uv sync
    docker compose up -d db
    sleep 3
    psql postgresql://fandom:fandom@localhost:5432/fandom_radar < db/schema.sql
    uv run python3 -m scripts.seed_categories

# Start the Postgres database
db:
    docker compose up -d db

# Run the Streamlit dashboard
run:
    docker compose up -d db
    uv run python -m streamlit run dashboard/app.py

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

# Run tests
test:
    uv run pytest tests/ -v
