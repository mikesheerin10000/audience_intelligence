# Fandom Radar

Cross-platform attention radar that detects content topics experiencing unusual growth across Google Trends, YouTube, Reddit, Kindle, TikTok, and trade press. Built for TV development producers to identify pitchable fandom opportunities before they become mainstream.

## Quick Start

Prerequisites: Python 3.12+, PostgreSQL, [uv](https://docs.astral.sh/uv/), [just](https://github.com/casey/just)

```bash
cp .env.example .env   # fill in your API keys
just setup             # install deps, create db, load schema, seed data
just run               # start the dashboard
```

In a separate terminal, run the discovery pipeline:

```bash
just pipeline          # discover + score topics for today
```

## Commands

```
just setup             # first-time setup (install, db, schema, seed)
just run               # start Streamlit dashboard
just pipeline          # run daily discovery pipeline
just pipeline 2026-02-08  # run pipeline for a specific date
just test              # run tests
```

## API Keys

Copy `.env.example` to `.env` and fill in what you have. Only `DATABASE_URL` is required -- each source gracefully skips if its key is missing.

| Key | Source | Required |
|-----|--------|----------|
| `YOUTUBE_API_KEY` | YouTube Data API v3 | No |
| `REDDIT_CLIENT_ID` / `SECRET` | Reddit API | No |
| `RAINFOREST_API_KEY` | Kindle bestseller data | No |
| `ANTHROPIC_API_KEY` | Claude for fandom profiling | No |

## Architecture

```
Sources (6 adapters)  -->  Engine (scoring + profiling)  -->  Dashboard (Streamlit)
   google_trends             topic_resolver                     whats_popping
   youtube                   spike_detector                     topic_detail
   reddit                    cross_platform                     source_health
   kindle                    fandom_profiler                    settings
   tiktok_proxy              pitch_evidence
   trade_press
```

## Docker

```bash
docker compose up      # starts Postgres + dashboard
```
