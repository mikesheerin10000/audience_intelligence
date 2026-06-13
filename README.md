# Audience Intelligence

Audience Intelligence is a FastAPI and React application for finding audience signals around books and fandom topics. It monitors Kindle rankings, TikTok activity, Google Trends, Reddit, Wikipedia, AO3, Goodreads, Tumblr, Bluesky, Open Library, TMDB, Google Books, Threads, and optional Instagram data, then surfaces spike alerts and tracked-topic metrics in the web UI.

## Requirements

- Python 3.12
- Node.js 20 or newer
- Docker
- `uv`
- `just`
- PostgreSQL 16 for local development

## Local Setup

```bash
cp .env.example .env
just setup
just api
just frontend
```

Open the frontend at `http://localhost:5173`. The API runs at `http://localhost:8000`.

For a new local database, seed Kindle categories and initial ranking history with:

```bash
just bootstrap-kindle
```

## Configuration

`DATABASE_URL` is required. The application skips source integrations whose API keys are not configured.

Common environment variables:

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection string |
| `BOOTSTRAP_ADMIN_USERNAME` | First admin user created on startup |
| `BOOTSTRAP_ADMIN_PASSWORD` | First admin password |
| `KEEPA_API_KEY` | Kindle bestseller and BSR data |
| `ENSEMBLEDATA_API_TOKEN` | TikTok, Instagram, and Threads data |
| `OPENROUTER_API_KEY` | LLM-backed source resolution and book extraction |
| `SERPAPI_KEY` | Google Trends and search fallback data |
| `TUMBLR_API_KEY` | Tumblr tag activity |
| `SMTP_*` | Email digest delivery |
| `SLACK_WEBHOOK_URL` | Slack digest delivery |

## Common Commands

```bash
just setup              # install dependencies, start local Postgres, load schema, run migrations
just api                # run the FastAPI backend
just frontend           # run the Vite frontend
just migrate            # apply database migrations
just test               # run backend tests
just lint               # run Python lint and format checks
just kindle-scan        # scan tracked Kindle categories
just kindle-detect      # detect Kindle ranking spikes
just tiktok-scan        # scan tracked TikTok groups and detect spikes
just pipeline           # run the full daily discovery pipeline
just quick              # refresh existing tracked-topic metrics only
just sync-prod-db       # replace local Postgres with a Railway production snapshot
```

Run `just --list` for the full command list.

## Production

The Docker image builds the frontend, serves it from FastAPI, applies pending migrations on startup, and exposes `/healthz`.

Production background jobs are separate commands:

```bash
uv run python -m jobs.nightly_kindle --top-n 100
uv run python -m jobs.nightly_tiktok
uv run python -m jobs.daily_discovery --mode refresh --force
uv run python -m jobs.nightly_monitor --max-age-hours 30
```

The monitor job checks freshness markers written by the nightly Kindle, TikTok, and refresh jobs. Set `NIGHTLY_MONITOR_SLACK_WEBHOOK_URL` if monitor failures should also post to Slack.

## Tests

```bash
just test
cd frontend && npm test
```

CI runs backend tests against PostgreSQL and frontend tests with Vitest.
