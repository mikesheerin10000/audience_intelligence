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

# Run tests
test:
    uv run pytest tests/ -v
