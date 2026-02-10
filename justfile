# First-time setup: install deps, create db, load schema, seed data
setup:
    uv sync
    createdb fandom_radar 2>/dev/null || true
    psql postgresql://jerryxiang@localhost:5432/fandom_radar < db/schema.sql
    uv run python3 -m scripts.seed_categories

# Run the Streamlit dashboard
run:
    uv run python -m streamlit run dashboard/app.py

# Run the daily discovery pipeline
pipeline date="":
    uv run fandom-radar {{ if date != "" { "--date " + date } else { "" } }}

# Run tests
test:
    uv run pytest tests/ -v
