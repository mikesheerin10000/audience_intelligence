# Agent Pipeline: How Discovery and Corroboration Work

This document explains the full flow from spike detection to corroboration to
triage, and clarifies the relationship between "Agent Findings" (discovery
alerts) and "Portfolio Signals" (tracked topic metrics). These are two
independent systems.

---

## Two Independent Systems

### 1. Discovery Alerts (Agent Findings)

**Purpose**: Find NEW books spiking across the internet, whether or not they're
tracked.

- Stored in: `discovery_alert` table
- Shown on:
  - Home page "Agent Findings" section: curated shortlist of recent `high` alerts
  - Home page "Review Queue" section: qualifying `medium` alerts
  - Source-specific alert views / alert APIs: raw alert inventory, including `high` alerts that do not make the curated homepage shortlist
- Triggered by: Spike detectors (Kindle BSR, TikTok book mentions)
- Corroboration: Runs immediately at detection time for spiking books
- Timing: new `high` / `medium` alerts can reach Agent Findings or Review Queue
  as soon as the Kindle/TikTok scan+detection jobs finish; they do not wait for
  the later refresh/scoring pipeline run
- Auto-promote: When an alert triages as `high` or hits the Kindle-only auto-surface gate, it is automatically promoted to a tracked topic (gated by `AUTO_PROMOTE_HIGH`). The agent then spawns `resolve_sources` and `investigate` jobs to set up the topic.

Important distinction:
- `triage_status='high'` means the alert cleared the corroboration threshold.
- Appearing in the homepage "Agent Findings" section is a second step: dashboard curation.
- Curated-out `high` alerts do **not** become Review Queue items. Review Queue is only for `medium` alerts.
- Once surfaced, Agent Findings also has a per-user Inbox state: marking a title
  `Seen` removes it from that user's Inbox without removing it from the tracked
  Watchlist / Portfolio topic. The title can re-enter Agent Findings later if a
  newer promoted alert is recorded for it.

### 2. Portfolio Signals (Tracked Topic Metrics)

**Purpose**: Monitor ongoing metric changes for IPs you're already tracking.

- Stored in: `signal_snapshot` table
- Shown on: Home page "Portfolio Signals" section, Topic Detail pages
- Triggered by: Measurement phase in daily pipeline (Step 5)
- Only runs for topics with `status IN ('active', 'watching')` in the `topic` table
- No corroboration -- these are raw metric snapshots per source
- Operationally this is what `nightly-refresh` updates; it is separate from the
  immediate discovery-alert corroboration/triage path above

**Key distinction**: Discovery alerts can surface books that don't exist in the
`topic` table at all. Portfolio signals only exist for tracked topics.

---

## Discovery Pipeline Flow

### Step 1: Raw Data Ingestion (Daily)

The daily pipeline (`jobs/daily_discovery.py`) runs source-specific discovery
phases that fetch fresh data:

| Step | Source | What it does |
|------|--------|--------------|
| 1 | Kindle | Shared `run_shared_kindle_scan()` -- pulls the configured bestseller depth (`KINDLE_BESTSELLER_LIMIT`), deduplicates ASIN fetches across tracked categories, and writes the freshly merged `kindle_ranking` rows |
| 2 | Google Trends | `GoogleTrendsSource.discover()` -- fetches trending topics in configured categories |
| 3 | Reddit | `RedditSource.discover()` -- fetches trending posts from meta-subreddits |
| 3b | TikTok | `TikTokSource.discover()` -- fetches posts from tracked hashtag groups via EnsembleData, then `detect_spiking_books(..., store_alerts=True)` writes autonomous `tiktok_book` alerts |
| 3c | Instagram | Gated by `INSTAGRAM_MODE` setting. Currently `keyword_only`: runs keyword searches for topics linked to tracked hashtag groups. Writes to `instagram_keyword_daily`. Set to `disabled` to skip entirely. |

### Step 2: Spike Detection (Post-Ingestion)

After ingestion, spike detectors analyze the accumulated data for anomalies.
These run as separate scripts (called from daily pipeline or independently):

#### Kindle BSR Spikes (`engine/bsr_detector.py`)

```
detect_bsr_spikes_all_subcategories(category_id)
  -> For each book in category:
     Compare 7d avg BSR vs 30d avg BSR
     If improvement >= 50% AND velocity_ratio >= 1.5:
       -> SPIKE DETECTED
```

- Scans ALL books in tracked Kindle categories, not just tracked topics
- If `is_likely_promo` (price drop coincides with BSR spike), corroboration is skipped
- Otherwise, `corroborate_spike()` runs immediately (see Step 3)

#### TikTok Book Spikes (`engine/tiktok_book_detector.py`)

```
detect_spiking_books(as_of_date)
  -> Aggregate book mention counts across ALL tracked hashtag groups
  -> For each book mentioned:
     Compare 7d avg mentions vs 30d avg mentions
     If improvement >= 50% AND velocity_ratio >= 1.5:
       -> SPIKE DETECTED
```

- Extracts book titles from TikTok post captions using LLM
- Scans across all tracked hashtag groups (not limited to tracked topics)
- `corroborate_tiktok_book()` runs immediately for each spiking book

#### TikTok Hashtag Spikes (`engine/tiktok_detector.py`)

- Detects spikes in hashtag-level metrics (post count, views, likes)
- Stored with EMPTY corroboration (subject is a hashtag group, not a specific book)
- These do NOT appear as "Agent Findings" with high confidence

#### Instagram Hashtag Spikes (`engine/instagram_detector.py`)

- Same as TikTok hashtag spikes but for Instagram groups
- Also stored with empty corroboration
- Currently Instagram discovery is in `keyword_only` mode (not generating
  hashtag-level spike alerts)

### Step 3: Corroboration (Immediate, at Detection Time)

Corroboration runs in parallel across multiple platforms THE MOMENT a book-level
spike is detected. It does NOT wait for a later pipeline step.

Across search/social sources, corroboration now uses multiple query candidates
per title (for example full title + author, normalized title + author, bare
title fallback). Returned payloads include match-debug fields where available:
`matched_query`, `match_confidence`, and `ambiguous_match`.

Generic-title hardening now sits inside this layer too. Short or highly generic
titles such as "The Tenant", "Rare Blend", or "Maybe It's Fate" are treated as
ambiguous unless the corroborating content also carries stronger evidence such
as the author name or a clear disambiguator like `novel` / `series`. This keeps
the lower alert threshold from surfacing landlord posts, generic "fate" videos,
or other string-overlap false positives as discovery wins.

#### Kindle BSR spike corroboration (`engine/corroboration.py:corroborate_spike`)

Automatic Kindle alert corroboration checks 6 sources in parallel. Instagram
auto-corroboration is disabled by default for this automatic path.

| Source | What it checks |
|--------|----------------|
| Google Trends | Live search interest using query-candidate fallback and validated match metadata |
| Wikipedia | Search-resolved article selection + recent pageviews for the best validated page |
| Reddit | Validated post matches for title/author context across query candidates |
| TikTok | Validated caption matches across query candidates (not raw keyword hits) |
| Google News | Validated Google News matches with query-candidate fallback and match metadata |
| Google Search | Validated Google organic matches with query-candidate fallback and match metadata |
| Web Intel | Perplexity research prompt seeded with query candidates; payload includes candidates used |

Also generates an AI digest (2-3 sentence executive briefing via Claude) if any
corroboration data is found.

Important distinction:
- `web_intel` / "Web Intelligence" is one corroboration source. It uses
  Perplexity research to look for media coverage, fan buzz, viral moments, and
  broader cultural conversation.
- `ai_digest` / "AI Brief" is the synthesized cross-source takeaway. It uses
  Claude to summarize the full corroboration picture across all available
  sources, which can include `web_intel` plus Google Trends, Reddit,
  Wikipedia, TikTok/Instagram, and search/news results.
- These are not the same output and they do not use the same model. Web
  Intelligence is the narrower web-research input; AI Brief is the combined
  interpretation.

#### TikTok book spike corroboration (`engine/tiktok_book_detector.py:corroborate_tiktok_book`)

Automatic TikTok book corroboration checks 6 sources in parallel (parity with
the current Kindle search/news corroboration set, minus TikTok since that's the
originating source, and with Instagram disabled by default here too).

| Source | What it checks |
|--------|----------------|
| Google Trends | Live search interest (requires SERPAPI_KEY) |
| Google News | Matched news coverage via SerpApi |
| Google Search | Matched web results via SerpApi |
| Wikipedia | Recent pageview data |
| Reddit | Posts mentioning the title |
| Kindle | BSR data from our DB (date-scoped for backfill reproducibility) |
| Web Intel | Perplexity research for cultural momentum, fan buzz, media coverage |

The API detail / track flow for TikTok books also primes asynchronous
corroboration state. The drawer returns:

- `corroboration_state`: `pending | ready | error`
- `corroboration_updated_at`
- `corroboration_source_statuses` per source:
  `matched | empty | unavailable | error | filtered_ambiguous | filtered_low_confidence`

In automatic TikTok alert corroboration (not the detail/track drawer path),
Instagram can be intentionally skipped and surfaced as `disabled` so operators
can distinguish "intentionally skipped" from "empty."

Manual/detail flows still support explicit Instagram checks:
- Kindle: `/api/kindle/book/{asin}/instagram/refresh` for direct refresh
- Kindle full/detail + TikTok detail service: opt-in Instagram corroboration

### Step 4: Triage (Scoring)

Immediately after corroboration data is attached, `triage_alert()` scores the
alert:

```
engine/triage.py:score_corroboration(corr_dict, source)
  -> Per-source scoring (max points vary by source):
     google_trends: up to 15 pts
     reddit:        up to 15 pts
     wikipedia:     up to 12 pts
     tiktok:        up to 12 pts
     web_intel:     up to 12 pts
     instagram:     up to 10 pts
  -> Usability gate before scoring:
     ambiguous_match=true => source contributes 0
     match_confidence < 0.6 => source contributes 0
     (sources without match metadata keep legacy behavior)
  -> Origin signal bonus:
     TikTok book alerts get extra points for strong originating spike strength
     (improvement + volume + velocity)
     Kindle alerts get a smaller origin bonus from BSR strength + improvement
  -> Breadth bonus: +10 per confirming source (max 4 sources = +40)
  -> Strong signal bonus: +10 if any source hits high-confidence thresholds
  -> TikTok `high` gate:
     `tiktok_book` alerts only reach `high` when corroboration is strong AND
     the originating TikTok spike is itself strong enough
  -> Final score determines triage_status:
     >= 30: "high"   (surfaces as Agent Finding on home page)
     >= 20: "medium" (surfaces in the manual review queue)
     <  20: "noise"
```

In practice this means the agent now auto-triages a broader slice of plausible
discoveries into `high` without waiting for the older `>= 60` bar. The
generic-title gate above is what keeps that lower threshold usable in
production.

The corroboration number shown in the dashboard UI is now labeled as an
"internal rank" rather than "internal score." This is deliberate: it is an
internal ordering signal used to compare alerts against one another, not a
probability or literal measure of adaptation-readiness.

The Kindle-specific auto-surface gate still exists in code as a secondary
promotion path for strong `medium` alerts when the originating BSR spike is
solid and at least one other source confirms the signal. With the current
`high >= 30` threshold, the Kindle-only gate now covers the top end of the
`medium` band (`>= 28` plus a strong origin spike and at least one confirming
source). Most surfaced Kindle alerts will still reach `high` directly, but the
medium-only path remains reachable for narrower early signals.

### Step 4b: Dashboard Curation (Homepage Agent Findings Shortlist)

After triage, the dashboard applies an additional shortlist step before showing
items in the homepage "Agent Findings" section:

- Only recent `high` alerts are considered
- Alerts must clear a defensive broader-signal gate on persisted source scores
- Alerts are excluded if the stored AI Brief explicitly describes them as low
  signal / not a real breakout
- Remaining alerts are ranked by a dashboard priority function that blends
  corroboration rank, recent improvement, and recency
- Duplicate sightings of the same book are collapsed
- The current user's `Seen` state suppresses titles they already cleared, until
  newer promoted evidence arrives for that same tracked topic
- The homepage list is capped (`_DASHBOARD_FINDINGS_LIMIT`)

This means:
- `high` alert != guaranteed homepage Agent Finding
- Curated-out `high` alerts remain visible through source-specific alert views
  and APIs
- Only `medium` alerts appear in Review Queue

The daily pipeline also runs `triage_pending_alerts()` (Step 7) which re-scores
any alerts that are still `pending` or `NULL` triage status from the last 30
days. This catches alerts where triage failed on first attempt. It does NOT
re-run corroboration -- it re-scores using existing corroboration data.

---

## Demo Audit and Remediation

For demo prep and post-incident cleanup, the repository now includes two
operator scripts:

- `scripts/audit_demo_data.py`
  - read-only JSON report
  - flags promoted alerts whose AI Brief mentions sources that are not present
    in the current corroboration payload
  - flags topics with configured sources that have no backing snapshot data
  - flags discovery alerts whose deep-link target is stale or no longer
    reviewable
  - flags tracked topics with Goodreads enabled but no meaningful monthly
    review history
- `scripts/remediate_demo_data.py`
  - safe by default: does nothing unless explicit action flags are passed
  - `--dismiss-stale-discoveries`
  - `--rerun-goodreads-backfills`
  - `--clear-ai-brief-conflicts`
  - `--prune-dead-sources`
- `scripts/prune_topic_sources.py`
  - shared dead-source detection for `topic.source_config`
  - dry-run by default, `--apply` to persist cleanup
  - treats `keepa` config as backed by `kindle` snapshots

Recommended operator flow:

1. Run `python -m scripts.audit_demo_data` and inspect the JSON report.
2. Decide which class of drift actually needs correction for the upcoming demo.
3. Re-run with `python -m scripts.remediate_demo_data` plus only the specific
   mutation flags you want.
4. Re-run the audit and confirm the targeted issue count dropped.

### Step 4c: Rescue For Stranded Alerts

Recent book alerts can also be rescued outside the daily pipeline via
`engine/triage.py:rescue_recent_alerts()`.

- Scope: recent `kindle` and `tiktok_book` alerts
- Purpose: recover alerts that were stranded with weak, stale, or missing
  corroboration
- Default behavior: stored-only rescue (re-scores existing corroboration with no
  live provider calls)
- Optional mode: live re-corroboration can be explicitly enabled
  (`refresh_corroboration`) before re-triage
- `--dry-run` guardrail: no writes and no notifications (separate from live
  corroboration refresh mode)
- UI path: Operations -> Alert Rescue -> `Refresh corroboration from live
  providers`

This is the intended recovery path for recent alerts that the initial detection
or daily re-triage flow did not surface correctly. It is separate from
`triage_pending_alerts()`: pending triage only re-scores stored payloads.
Rescue now behaves the same by default and only pulls fresh corroboration in
explicit live re-corroboration mode.

Provider quotas mainly matter when operators explicitly enable live
re-corroboration during rescue. On the synced production snapshot from March
29, 2026, a historical 90-day live-refresh dry-run scanned 335 alerts and found
83 alerts that would change, including 5 that would become newly `high`, but it
also exhausted EnsembleData's daily cap partway through the run. Stored-only
rescue (the current default) does not have that live-provider quota exposure.

### Step 5: Notification

If an alert is newly scored as `high` or becomes Kindle-auto-surfaceable, the system sends a notification. Slack
still uses the shared webhook path, while email now fans out to every user with
`alert_email_enabled = TRUE` and a non-blank `email_address` in
`user_notification_settings`. Batch notifications still run through
`notify_high_alerts()`, and single-alert promotions (including rescue
promotions) notify immediately via `_notify_single_alert()`.

Digest delivery is also per-user now. The Notifications page (`/digest`) saves
each authenticated user's own `email_address`, `digest_email_enabled`,
`alert_email_enabled`, and `frequency`. SMTP credentials remain operator-managed
in server config / `.env`; end users only manage their own destination and
preferences in the UI.

Threshold or lookback-window tuning should be evaluated only after dry-run
rescue backtests. If rescue still fails to surface useful recent alerts, then
it makes sense to revisit the primary detection window or `medium` / `high`
thresholds.

---

## What Does NOT Get Corroborated

- **Hashtag-level spikes** (TikTok groups, Instagram groups): These are stored
  with empty corroboration because the subject is a hashtag, not a specific book.
  They'll be triaged as `noise` by `triage_pending_alerts()`.

- **Portfolio signal changes**: The measurement phase writes to `signal_snapshot`
  but never triggers corroboration. Portfolio signals are shown separately on
  the home page and use their own week-over-week comparison logic.

- **Promo-flagged Kindle spikes**: If a BSR spike coincides with a price drop,
  `is_likely_promo` is set and corroboration is skipped (the spike is likely
  driven by a deal, not organic interest).

---

## Daily Pipeline Phase Order

From `jobs/daily_discovery.py:run_daily_pipeline()`:

| Phase | Name | Full | Quick | Discovery | Refresh |
|-------|------|------|-------|-----------|---------|
| 1 | Kindle discovery | Runs | Skipped | Skipped | Skipped |
| 2 | Google Trends discovery | Runs | Skipped | Runs | Skipped |
| 3 | Reddit discovery | Runs | Skipped | Runs | Skipped |
| 3b | TikTok discovery | Runs | Skipped | Skipped | Skipped |
| 3c | Instagram discovery (if enabled) | Runs | Skipped | Skipped | Skipped |
| 4 | Topic resolution | Runs | Skipped | Runs | Skipped |
| 5 | Measurement (signal_snapshot) | Runs | Runs (existing-signal topics only) | Skipped | Runs for active watchlist topics with existing signals |
| 6 | Daily scoring (cross_platform) | Runs | Runs | Skipped | Runs |
| 7 | Alert triage (re-score pending) | Runs | Runs | Skipped | Runs |

Operationally, Railway production currently uses a small split schedule and a
freshness monitor rather than one monolithic nightly full run:

- `nightly-kindle` (`20 6 * * *`):
  `uv run python -m jobs.nightly_kindle --top-n 100`
- `nightly-tiktok` (`20 6 * * *`):
  `uv run python -m jobs.nightly_tiktok`
- `nightly-refresh` (`50 10 * * *`):
  `uv run python -m jobs.daily_discovery --mode refresh --force`
- `nightly-monitor` (`30 12 * * *`):
  `uv run python -m jobs.nightly_monitor --max-age-hours 30`

`uv run python -m jobs.daily_discovery --mode discovery` remains available as a
manual discovery-scout run, but there is no separate `nightly-discovery-scout`
Railway service configured at the moment.

Operational note:
- `nightly-kindle` and `nightly-tiktok` create discovery alerts in the same
  process as their scans, so Agent Findings / Review Queue may change before
  `nightly-refresh`
- `nightly-kindle` does not live-corroborate every nightly BSR candidate; this
  keeps provider quota under control and leaves live corroboration to manual
  rescue/review paths
- `nightly-refresh` should follow them if you want the freshest tracked-topic
  metrics and scores, but it only measures active watchlist topics with existing
  signals and is not required for newly detected Kindle/TikTok alerts to appear
- There is no separate nightly corroboration-refresh service; live
  re-corroboration is reserved for manual rescue because it can spend provider
  quota quickly
- Each successful nightly job writes an `app_config` marker under
  `nightly_job_success:<job>`. `nightly-monitor` checks those markers and exits
  non-zero when Kindle, TikTok, or refresh has not completed within the age
  window. Set `NIGHTLY_MONITOR_SLACK_WEBHOOK_URL` on the monitor service to post
  direct Slack alerts.

`--quick` remains a manual operator shortcut for measurement + scoring on topics
that already have signal history. The full mode remains available for recovery
and one-off backfills, but it is no longer the recommended single nightly cron.

---

## Promoting a Discovery to a Tracked Topic

### Automatic (default)

When `triage_alert()` scores an alert as `high` for the first time:

1. `engine/promoter.auto_promote_alert()` is called
2. Guards: skips if alert is already promoted, or flagged as `is_likely_promo`
3. Creates a `topic` row via `engine/topic_resolver.create_topic()`
4. Executes promote writes (link source data, add to watchlist, mark alert promoted)
5. Backfills TikTok signals if the source is TikTok
6. Spawns `resolve_sources` and `investigate` as background subprocesses
7. Notification fires (Slack/email)

Controlled by `AUTO_PROMOTE_HIGH` env var (default `"1"` = enabled, set `"0"` to
disable and revert to manual-only).

Operationally, the automatic path is:

1. Detect a book-level spike from Kindle BSR or TikTok book mentions
2. Run corroboration immediately across the supported sources for that alert type
3. Auto-triage the alert into `high`, `medium`, or `noise`
4. If it lands in `high` (or qualifies for the Kindle auto-surface exception),
   promote it into a tracked topic and start setup jobs
5. Once setup/backfill completes, the book can begin producing Portfolio
   Signals like any other tracked topic

### Manual

Users can still promote any alert via the UI:

1. User clicks "Promote" on an alert card
2. `api/routes/alerts.py:promote_alert()` calls the same shared promote logic
   in `engine/promoter.py`
3. Optionally enriches Kindle alerts with LLM-based category classification
4. Optionally queues auto-setup jobs via the API's job system

---

## Key Files

| File | Purpose |
|------|---------|
| `jobs/daily_discovery.py` | Orchestrates the full daily pipeline |
| `engine/bsr_detector.py` | Kindle BSR spike detection + corroboration trigger |
| `engine/tiktok_book_detector.py` | TikTok book mention spike detection + corroboration |
| `engine/tiktok_detector.py` | TikTok hashtag-level spike detection (no corroboration) |
| `engine/instagram_detector.py` | Instagram hashtag-level spike detection (no corroboration) |
| `engine/corroboration.py` | All corroboration functions (Google Trends, Google News/Search, Reddit, Wikipedia, TikTok, Instagram, web intel) |
| `engine/triage.py` | Scoring algorithm, triage assignment, notification |
| `engine/base_detector.py` | `store_unified_alert()` -- writes to `discovery_alert` and triggers immediate triage |
| `engine/promoter.py` | Auto-promote logic, shared promote writes, TikTok signal backfill |
| `engine/cross_platform.py` | Portfolio scoring for tracked topics (separate from discovery) |
| `config/scoring_weights.py` | Thresholds for strong signals, max points per source |
| `scripts/validate_corroboration.py` | Diagnostic: tests each corroboration API across multiple fixture books/cases |
| `scripts/audit_demo_data.py` | Read-only audit for AI Brief drift, stale deep-links, Goodreads gaps, and dead source config |
| `scripts/remediate_demo_data.py` | Explicit flag-gated demo cleanup actions built on the audit report |
| `scripts/prune_topic_sources.py` | Dry-run/apply cleanup for `topic.source_config` entries without backing snapshots |
