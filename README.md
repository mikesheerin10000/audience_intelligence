# Audience Intelligence

Cross-platform attention radar that detects content topics experiencing unusual growth across Kindle bestsellers, TikTok hashtags, Google Trends, and Reddit. Built for TV development producers to identify pitchable fandom opportunities before they become mainstream.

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

## Authentication

The app now uses database-backed accounts and session cookies instead of `AUTH_USERS` basic auth.

- Set `BOOTSTRAP_ADMIN_USERNAME` and `BOOTSTRAP_ADMIN_PASSWORD` in your environment to create the first admin account.
- The bootstrap admin is created on app startup if no active admin exists yet.
- Admin-created users must change their temporary password on first sign-in.

## Commands

Run `just --list` for all available commands. Key ones:

```
just setup               # first-time setup (install, Docker Postgres, schema, seed)
just api                 # start FastAPI backend
just frontend            # start Vite dev server
just sync-prod-db        # replace local Docker Postgres with Railway production data
just pipeline            # run daily discovery pipeline (discover + measure + score)
just quick               # quick pipeline (measure + score only, no discovery)
just kindle-scan         # scan tracked Kindle categories via Keepa
just kindle-detect       # run spike detection on existing ranking data
just tiktok-scan         # scan tracked TikTok hashtag groups + detect spikes
just tiktok-warmup 1     # backfill 30 days of TikTok data for a hashtag group
just instagram-scan      # optional Instagram scan (currently disabled by default in prod)
just resolve 42          # AI-powered source identifier discovery for topic 42
just investigate 42      # backfill all sources + score for topic 42
just test                # run tests
just lint                # run ruff linter + formatter check
```

## Architecture

```
Frontend (React + Vite)        FastAPI Backend             Background Jobs
=======================        ==============             ===============
DailyBrief (Kindle scan) --> /api/operations/kindle/scan --> scan + detect spikes
TikTokDiscovery           --> /api/operations/tiktok/scan --> scan + detect spikes
                          <-- /api/alerts                <-- discovery_alert table
TopicDetail               --> /api/topics/{id}/metrics   <-- signal_snapshot table
```

**Data flow**: Source scanners (Kindle, TikTok, and optional Instagram flows) write raw data to source-specific tables, then spike detectors write to a unified `discovery_alert` inbox. The Kindle scanner now uses the shared `KINDLE_BESTSELLER_LIMIT` to pull the configured depth across the daily pipeline and the `just kindle-scan` command, while `bootstrap-demo` still pins `top_n=50` for legacy seed runs. When a user promotes an alert to a topic, AI resolves source identifiers and backfills historical data from the active source set into `signal_snapshot`. A composite velocity score is computed across all sources.

**Production scheduling**: Railway production is currently split across three nightly services plus one freshness monitor instead of one monolithic full pipeline:

- `nightly-kindle` (`20 6 * * *`):

  ```bash
  uv run python -m jobs.nightly_kindle --top-n 100
  ```

- `nightly-tiktok` (`20 6 * * *`):

  ```bash
  uv run python -m jobs.nightly_tiktok
  ```

- `nightly-refresh` (`50 10 * * *`):

  ```bash
  uv run python -m jobs.daily_discovery --mode refresh --force
  ```

- `nightly-monitor` (`30 12 * * *`):

  ```bash
  uv run python -m jobs.nightly_monitor --max-age-hours 30
  ```

`nightly-kindle` and `nightly-tiktok` run scan and detection inside a single Python process so detection still runs after a partial-but-useful scan. Kindle detection intentionally skips live corroboration in the nightly path to avoid spending provider quota on every raw BSR candidate; alert rescue/manual review can refresh corroboration when needed. `nightly-refresh` measures only active watchlist topics with existing signals, then scores and re-triages pending alerts; it does not live-refresh corroboration providers. Each successful nightly job records an `app_config` freshness marker. `nightly-monitor` reads those markers and exits non-zero if Kindle, TikTok, or refresh has not completed within the configured age window.

Railway setup:

1. Set `nightly-kindle` start command to `uv run python -m jobs.nightly_kindle --top-n 100`.
2. Set `nightly-tiktok` start command to `uv run python -m jobs.nightly_tiktok`.
3. Set `nightly-refresh` start command to `uv run python -m jobs.daily_discovery --mode refresh --force`.
4. Add a `nightly-monitor` cron service with start command `uv run python -m jobs.nightly_monitor --max-age-hours 30`.
5. Set `NIGHTLY_MONITOR_SLACK_WEBHOOK_URL` on `nightly-monitor` if you want direct Slack alerts. If it is unset, the job still fails loudly in Railway logs.
6. Keep cron schedules staggered if possible so Kindle/TikTok finish before refresh, and monitor runs after refresh.

`uv run python -m jobs.daily_discovery --mode discovery` still exists as the discovery-scout command, but there is no separate `nightly-discovery-scout` Railway service configured right now. There is also no separate nightly corroboration refresh job: live re-corroboration is a quota-sensitive recovery flow exposed manually through Operations -> Alert Rescue -> `Refresh corroboration from live providers`. Keep `uv run python -m jobs.daily_discovery` as a manual full-run fallback rather than the primary production cron.

**Spike detection**: Both Kindle and TikTok detectors compare 7-day vs 30-day rolling averages. A spike fires when improvement >= 50% and velocity ratio >= 1.5x.

Kindle `high` alerts now require a score of at least 30. A separate Kindle-only auto-surface gate can still promote strong medium alerts (typically scoring 28+) when the origin spike is solid and at least one other source confirms the signal, letting operators see promising Kindle stories before they reach the global `high` band.

## Data Sources

| Source | How it works | Cost |
|--------|-------------|------|
| **Kindle** | Keepa API: bestseller ASINs + BSR history | ~$66/month |
| **TikTok** | EnsembleData API: posts by hashtag, daily engagement metrics | ~$100/month |
| **Instagram** | EnsembleData API: hashtag media counts + top posts | Shared with TikTok; currently disabled by default |
| **Google Trends** | pytrends: trending searches + rising queries | Free |
| **Reddit** | Public JSON API for daily discovery; Arctic Shift dumps for historical | Free |
| **Wikipedia** | Wikimedia REST API: daily page views (from Jul 2015) | Free |
| **AO3** | Works search with fandom tag + date filter | Free |
| **Goodreads** | Session-based scraping for review timelines | Free |
| **Tumblr** | API v2: fandom tag post counts | Free |
| **Bluesky** | Public API: post activity | Free |
| **Open Library** | Reading stats API | Free |
| **TMDB** | Movie/TV database API: popularity scores, vote counts | Free |
| **Google Books** | Volumes API: search rank proxies | Free |
| **Threads** | EnsembleData API: keyword search for posts + engagement | Shared with TikTok |
| **Arctic Shift** | Reddit historical dumps: deep backfill for subreddit activity | Free |

## API Keys

Copy `.env.example` to `.env` and fill in what you have. Only `DATABASE_URL` is required -- each source gracefully skips if its key is missing.

| Key | Source |
|-----|--------|
| `KEEPA_API_KEY` | Kindle bestseller + BSR history |
| `ENSEMBLEDATA_API_TOKEN` | TikTok + Instagram hashtag discovery |
| `OPENROUTER_API_KEY` | LLM for source resolution + book extraction |
| `SERPAPI_KEY` | Google Trends via SerpApi (reliable fallback) |
| `TUMBLR_API_KEY` | Tumblr fandom tag activity |

## Frontend Pages

| Page | Path | Purpose |
|------|------|---------|
| **Kindle** | `/` | BSR spike alerts. Select categories, run scans, triage spikes. |
| **TikTok** | `/tiktok` | Hashtag discovery. Spiking books, trending books, group management. |
| **Time Machine** | `/time-machine` | Replay Kindle spike detection at any historical date. |
| **Instagram** | `/instagram` | Legacy Instagram discovery surfaces; currently disabled by default. |
| **Topic Detail** | `/topics/:id` | Deep dive into a topic across all 15 sources with charts. |
| **Backtests** | `/backtests` | Research view of 12 backtested topics with full signal history. |
| **Operations** | `/operations` | Run pipelines and backfills from a single console. |
| **Source Health** | `/source-health` | Data freshness and coverage across all sources. |

## Docker

```bash
docker compose up -d db    # start Postgres only
docker compose up          # start Postgres + API server
docker compose down        # stop (keeps data)
docker compose down -v     # stop and wipe database volume
```

To refresh local development data from Railway production, run `just sync-prod-db`. This assumes the Railway CLI is installed, you are logged in, and this repo is already linked to the correct Railway project and service. The command is destructive to your local Postgres data: it starts the local Docker `db` service, pulls a fresh custom dump through `railway run`, restores it into your local `DATABASE_URL`, and deletes the temporary dump file afterward.
