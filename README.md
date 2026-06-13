# Audience Intelligence

Audience Intelligence is a FastAPI and React application for finding audience signals around books and fandom topics. It monitors Kindle rankings, TikTok activity, Google Trends, Reddit, Wikipedia, AO3, Goodreads, Tumblr, Bluesky, Open Library, TMDB, Google Books, Threads, and optional Instagram data, then surfaces spike alerts and tracked-topic metrics in the web UI.

## Requirements

- Python 3.12
- Node.js 20 or newer
- Docker
- `uv`
- `just`
- PostgreSQL 16 for local development

## Local Development

```bash
cp .env.example .env
just setup
just api
just frontend
```

Local development runs the backend and frontend as separate dev servers. The API runs at `http://localhost:8000`; the Vite frontend runs at `http://localhost:5173` and proxies API calls to the backend.

For a new local database, seed Kindle categories and initial ranking history with:

```bash
just bootstrap-kindle
```

These local commands are for development only. They are not how the production app is hosted.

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

## Local Commands

```bash
just setup              # install dependencies, start local Postgres, load schema, run migrations
just db                 # start local Postgres
just api                # run the FastAPI backend
just frontend           # run the Vite frontend
just migrate            # apply database migrations
just bootstrap-kindle   # seed local Kindle ranking data
just test               # run backend tests
just lint               # run Python lint and format checks
```

Run `just --list` for the local developer command list. Advanced maintenance recipes remain in the `justfile`, but are hidden from the default list to keep the handoff surface focused.

## Railway Hosting

On Railway, the "app" is the Docker image built from `Dockerfile`. That image builds the React frontend, copies the static assets into `frontend/dist`, serves both the API and the frontend from FastAPI, applies pending migrations on startup, and exposes `/healthz`.

The Railway web service uses the Dockerfile `CMD`:

```bash
uv run python -m db.migrate && uv run uvicorn api.app:app --host 0.0.0.0 --port ${PORT:-8000}
```

Do not run `just api` or `just frontend` on Railway; those commands are only for local development.

Railway background services use separate start commands:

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
