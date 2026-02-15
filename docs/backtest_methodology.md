# Backtest Methodology

How we acquire historical Reddit data, find backtest candidates, and detect rising communities.

---

## 1. How the Reddit Data Was Acquired

### API endpoint

```
https://www.reddit.com/r/{subreddit}/search.json?q="topic+name"&restrict_sr=on&sort=new&limit=100&t=all
```

- No authentication needed. Requires a custom `User-Agent` header (Reddit blocks default Python user agents).
- Returns up to 100 posts per page. Paginate with `&after={token}` from `data.after`.
- Hard cap of ~1000 results regardless of pagination.
- Goes back **years** for less-active subreddits. For very active ones, the 1000-result cap may only cover weeks.

### Which subreddits were searched

Not the topic's dedicated subreddit -- **broader genre communities** where the topic gets *mentioned*. This captures organic interest from the general audience, not just the existing fanbase.

| Topic | Subreddits Searched | Results | Date Range |
|-------|-------------------|---------|------------|
| Heated Rivalry | r/RomanceBooks | 193 posts | Dec 2020 -- Feb 2026 |
| Heated Rivalry | r/MM_RomanceBooks | 242 posts | Jan 2023 -- Feb 2026 |
| Fourth Wing | r/Fantasy | 245 posts | Jun 2023 -- Feb 2026 |
| Fourth Wing | r/books | 42 posts | Jun 2023 -- Feb 2026 |
| Fourth Wing | r/suggestmeabook | 246 posts | Jun 2023 -- Feb 2026 |

### Fields extracted per post

- `created_utc` -- Unix timestamp, converted to calendar date
- `num_comments` -- comment count at time of API fetch
- `score` -- upvotes minus downvotes

### Rolling 7-day averages

For each calendar day, count posts and sum comments from that day across all searched subs. Divide by 7 for the trailing week average. This smooths sparse data: a topic mentioned 3 times in a month becomes a ~0.14/day rolling average rather than spiky single-day counts.

### Storage

Each day's metrics are stored as `signal_snapshot` rows:

| source | metric_name | meaning |
|--------|------------|---------|
| `reddit` | `posts_per_day_avg` | 7-day rolling average of daily post count |
| `reddit` | `comments_per_post_avg` | 7-day rolling average of comments per post |
| `reddit` | `community_count` | Number of distinct subreddits with mentions in the window |

Uses `ON CONFLICT DO NOTHING` to avoid overwriting dedicated-subreddit data that the daily pipeline writes for recent dates.

### Scoring

`engine/cross_platform.py` scores each historical date by feeding the signal_snapshot data into the spike detector (`engine/spike_detector.py`). The spike detector compares the 7-day metric values against 30-day and 90-day baselines to compute a velocity score (0-100). A topic going from 0.14 posts/day to 0.5 posts/day registers as a velocity spike because the 7-day average is significantly above the 30-day and 90-day baselines.

### Reusable script

This process is automated in `scripts/backfill_reddit_mentions.py`:

```bash
uv run python -m scripts.backfill_reddit_mentions \
  --topic-id 636 \
  --keywords "heated rivalry" "rachel reid" \
  --subreddits RomanceBooks MM_RomanceBooks \
  --rescore
```

Or via justfile:

```bash
just reddit-backfill 636 '"heated rivalry" "rachel reid"' 'RomanceBooks MM_RomanceBooks'
```

---

## 2. How Fourth Wing Was Found as a Candidate

The research process:

1. **Searched for recent adaptation announcements.** Looked for "book to screen adaptations 2024 2025" across Deadline, Variety, and THR. Fourth Wing (Rebecca Yarros) had an Amazon adaptation announced October 2023, with active development through 2024-2025.

2. **Evaluated candidate requirements:**
   - An active, sizable Reddit community (r/fourthwing has 184K subscribers)
   - A clear pre-adaptation period with existing organic discussion
   - Multiple subreddits with mentions (dedicated sub + broader genre communities)

3. **Checked subreddit existence and size** via `https://www.reddit.com/r/{sub}/about.json`, which returns subscriber count, creation date, and description without authentication.

4. **Verified broader community mentions** existed by running the search API against r/Fantasy, r/books, and r/suggestmeabook. Confirmed 500+ total posts across these communities spanning Jun 2023 -- Feb 2026.

5. **Criteria for a good backtest candidate:**
   - Clear inflection point (adaptation announced, show premiered, BookTok viral moment)
   - 12+ months of broader Reddit mentions before the inflection
   - Both a dedicated subreddit AND mentions in genre communities
   - Enough post volume to produce meaningful rolling averages (at least a few mentions per week in the active periods)

---

## 3. How to Find More Backtest Examples

### Strategy 1: Announced adaptations

Search Deadline, Variety, and The Hollywood Reporter for keywords like "optioned", "greenlit", "adaptation", "series order". Cross-reference titles against Reddit to confirm community presence. Good for finding clear inflection points (announcement date is a known event).

### Strategy 2: Viral book/media moments

Browse r/books and r/suggestmeabook for posts with 500+ upvotes mentioning a specific title. These represent organic discovery moments. Check if the title has a dedicated subreddit and look for the growth trajectory.

### Strategy 3: Kindle crossover

Take Kindle bestseller titles (especially from the `kindle` source data already in the pipeline) and check their Reddit footprint. Books that are selling well on Kindle AND generating Reddit discussion are strong candidates -- they show both commercial traction and community engagement.

### Strategy 4: Google Trends breakouts

Query the `google_trends_discovery` table for breakout queries. Search Reddit for matching communities. A breakout on Google Trends combined with an emerging Reddit community is exactly the kind of cross-platform signal the scoring pipeline is designed to detect.

### Strategy 5: Subreddit age analysis

Look for subreddits created in the last 6-12 months that have crossed 5K subscribers. Check `https://www.reddit.com/r/{sub}/about.json` -- the `created_utc` field gives creation date. Young, fast-growing subreddits often indicate a new IP or cultural moment.

---

## 4. Detecting Rising Subreddits Without Scanning Every One

### The core problem

Reddit provides **no historical subscriber data and no "fastest growing" endpoint**. The old `/api/trending_subreddits` is deprecated. You cannot retroactively get subscriber counts from last month. You must build your own time series by polling.

### The practical approach

1. **Build a watchlist** of subreddits to poll daily (~500-2000 subs).

2. **Seed the watchlist from multiple sources:**
   - Existing `reddit_community` rows in the database (already tracked)
   - `META_SUBREDDITS` from `config/categories.py` (genre hubs)
   - `BROADER_COMMUNITY_SUBREDDITS` from `config/categories.py` (cross-genre subs)
   - New subreddits discovered during the daily discovery pipeline
   - Subreddits mentioned in posts from monitored communities

3. **Poll `/r/{sub}/about.json` daily** for each watchlist entry. Store the subscriber count and active user count. This builds the time series that Reddit doesn't provide.

4. **Compute growth anomalies:** Flag subreddits where the 7-day subscriber growth rate exceeds 2x the historical standard deviation. A sub that normally grows 50 subscribers/week but suddenly grows 500/week is worth investigating.

5. **Rate limit math:**
   - Unauthenticated: ~30 req/min with 2-second delays. 500 subs takes ~17 minutes.
   - With OAuth (60 req/min): 2000 subs takes ~33 minutes.
   - This fits comfortably in a daily cron job.

### Third-party supplements

- **SubredditStats.com** has an API (`/api/list?sort={property}`) for growth rankings. Can filter by subscriber count ranges.
- **FrontPageMetrics.com** tracks fastest-growing subreddits. Web-only, no public API -- would need scraping.
- Neither is strictly necessary if you build your own polling pipeline, but they can help seed the initial watchlist.

### What you cannot do

- Get historical subscriber counts from before you started polling
- Discover subreddits that don't yet exist (you can only react quickly once they're created)
- Know about private or quarantined subreddits via the public API

---

## 5. How the Scoring Pipeline Works

### Data flow

```
Raw mentions (Reddit search API)
    |
    v
signal_snapshot table (daily metrics per topic/source/metric_name)
    |
    v
spike_detector.py (velocity scores: 7d vs 30d vs 90d ratios)
    |
    v
cross_platform.py (composite score: weighted by source, multiplied by platform breadth)
    |
    v
topic_score table (daily composite scores per topic)
```

### Spike detector (`engine/spike_detector.py`)

For each metric (e.g. `reddit/posts_per_day_avg`), the spike detector:

1. Pulls the last 90 days of values from `signal_snapshot`
2. Computes the 7-day average, 30-day average, and 90-day average
3. Calculates velocity as the ratio of short-term to long-term: `(7d_avg / 30d_avg)` and `(7d_avg / 90d_avg)`
4. Uses bootstrap scoring when there are fewer than 7 data points (caps score at 50)
5. Detects breakout patterns (sudden jumps from near-zero) and auto-scores them at 95+
6. Returns a velocity score from 0-100 for each metric

### Cross-platform composite (`engine/cross_platform.py`)

1. Collects the max velocity score from each source (Google Trends, Reddit, Kindle)
2. Applies source weights: Google Trends (1.0), Reddit (0.9), Kindle (0.7)
3. Counts how many platforms have velocity above the signal threshold (25)
4. Applies a breadth multiplier: 1 platform = 1.0x, 2 platforms = 1.8x, 3 platforms = 2.8x
5. Topics with existing adaptations get a 0.5x penalty
6. Final composite score is 0-100

### What this means for backtesting

When you backfill Reddit mention data for historical dates, the scoring pipeline can retroactively compute what the composite score *would have been* on each date. This lets you see whether the cross-platform signal detected the trend before the known inflection point (show premiere, adaptation announcement, etc.).
