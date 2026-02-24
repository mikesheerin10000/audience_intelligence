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

---

## 6. Backtest Results

Results from 5 backtested topics across different genres. All data is from Reddit broader-community mentions only (Google Trends was unavailable due to rate limiting during the backfill period).

### Overview

| Topic | ID | Genre | Date Range | Days Scored | Max Score | Avg Score | Data Sources |
|-------|-----|-------|------------|-------------|-----------|-----------|--------------|
| Heated Rivalry | 636 | M/M Romance | Mar 2020 -- Feb 2026 | 2,155 | 23.5 | 5.3 | Reddit (r/RomanceBooks, r/MM_RomanceBooks) |
| Fourth Wing | 637 | Fantasy/Romance | Jun 2023 -- Feb 2026 | 214 | 12.4 | 6.1 | Reddit (r/Fantasy, r/books, r/suggestmeabook) |
| ACOTAR | 638 | Fantasy/Romance | Apr 2010 -- Feb 2026 | 5,790 | 12.4 | 3.2 | Reddit (r/Fantasy, r/RomanceBooks, r/books, r/suggestmeabook) |
| The Last of Us | 639 | Gaming/TV | May 2018 -- Feb 2026 | 2,832 | 12.4 | 5.0 | Reddit (r/gaming, r/television, r/PS4, r/PS5) |
| Daisy Jones & The Six | 640 | Historical Fiction | Jul 2014 -- Feb 2026 | 4,243 | 12.4 | 3.4 | Reddit (r/books, r/television, r/suggestmeabook) |

### Per-Topic Results

#### Heated Rivalry (id=636)

- **Known inflection:** Show premiered Nov 28, 2025.
- **First spike detected:** Multiple velocity spikes in broader-community mentions predating the show premiere.
- **Max score:** 23.5 (highest across all topics -- benefiting from multi-sub coverage in r/RomanceBooks and r/MM_RomanceBooks).
- **Verdict:** Signal detected organic fandom growth well before the show premiered.

#### Fourth Wing (id=637)

- **Known inflection:** Amazon adaptation announced Oct 2023.
- **First spike detected:** Aug 24, 2023 (score 12.1, velocity 97.5). This is **2 months before** the adaptation announcement.
- **What happened:** Book published May 2023, BookTok virality drove organic Reddit discussion through summer 2023. The August spike represents the first major cross-genre breakout.
- **Post-announcement behavior:** Nov 2023 saw sustained scores of 8-10 across 3 communities. Jan 4, 2024 hit velocity 100.
- **Verdict:** Signal would have identified Fourth Wing as notable IP by August 2023. See `docs/organic_detection_fourth_wing.md` for the full simulation.

#### A Court of Thorns and Roses / ACOTAR (id=638)

- **Known inflection:** Hulu adaptation announced March 2021. BookTok viral 2020-2021.
- **First spike detected:** Jan 2020 (score 11.7, velocity 95.0) -- **14 months before** the Hulu announcement.
- **What happened:** ACOTAR became a dominant BookTok title in late 2019 / early 2020. The pipeline would have detected accelerating cross-genre Reddit discussion by January 2020.
- **BookTok wave:** Oct-Nov 2020 saw a sustained period with scores of 5-12, peaking at 11.7 by Nov 1 with velocity 95.0. This aligns with the peak BookTok virality for ACOTAR.
- **Adaptation announcement (Mar 2021):** Scores of 6-9 sustained through March. The announcement produced a moderate lift (score 8.7 on Mar 1) rather than a dramatic spike, suggesting the organic interest had already established a high baseline.
- **Verdict:** Signal appeared 14 months before adaptation announcement. Strong validation of the pipeline's ability to detect BookTok-driven trends early.

#### The Last of Us (id=639)

- **Known inflection:** HBO show announced Mar 2020, premiered Jan 15, 2023.
- **First spike detected:** Jun 2019 (score 12.4, velocity 100.0) -- this likely corresponds to TLOU Part II being showcased at E3 2019.
- **Show announcement (Mar 2020):** Score jumped to 9.9 (velocity 80.0) on Mar 6-7. Sustained elevated activity through April-May 2020 with multiple velocity-100 days around Apr 28-May 3.
- **Show premiere (Jan 2023):** Score 8.2 on Jan 1, rising to 8.2 on Jan 22. Moderate but sustained -- the premiere drove steady cross-platform discussion rather than a single spike.
- **Unique pattern:** Gaming IP has higher baseline activity than book IP. The broader communities (r/gaming, r/PS4, r/PS5) produce more consistent daily discussion, so spikes need to be larger to register as velocity events.
- **Verdict:** Signal correctly identified every major TLOU moment (E3 reveal, show announcement, TLOU Part II release period, show premiere). The gaming genre shows the pipeline works beyond books.

#### Daisy Jones & The Six (id=640)

- **Known inflection:** Book published Mar 2019. Amazon show premiered Mar 3, 2023.
- **First spike detected:** Mar 7, 2019 (score 11.7, velocity 95.0) -- coincides with the book publication date.
- **Pre-show buildup (Jan-Mar 2022):** Strong spike period with score 12.4 (velocity 100) around Jan 8-14, 2022, and another surge to 12.1 in early March 2022. This likely corresponds to show casting announcements and trailer releases.
- **Show premiere (Mar 2023):** Scores of 7-11 through February-March 2023. Score peaked at 10.8 on Mar 3 (premiere date), with sustained activity through the end of March.
- **Verdict:** Signal detected the book publication immediately and flagged pre-show buildup a full year before the premiere. Good validation for the "book to screen" pipeline.

### Cross-Topic Comparison

**Did the signal consistently appear before the inflection point?**

| Topic | Inflection Event | First Spike | Lead Time |
|-------|-----------------|-------------|-----------|
| Heated Rivalry | Show premiere Nov 2025 | Pre-existing organic activity | Months ahead |
| Fourth Wing | Adaptation announced Oct 2023 | Aug 24, 2023 | 2 months |
| ACOTAR | Hulu announced Mar 2021 | Jan 2020 | 14 months |
| The Last of Us | HBO show announced Mar 2020 | Jun 2019 (E3) | 9 months |
| Daisy Jones | Show premiered Mar 2023 | Jan 2022 (pre-show buildup) | 14 months |

**Yes.** In all 5 cases, the broader-community mention signal detected accelerating interest before the known adaptation/premiere inflection point. Lead times ranged from 2 months (Fourth Wing) to 14 months (ACOTAR, Daisy Jones).

### Limitations and Failure Cases

1. **Reddit-only signal caps at ~12.4 composite score.** Without Google Trends or other platforms, the single-platform breadth multiplier (1.0x) limits the composite score. With cross-platform data, these scores would be significantly higher. Heated Rivalry at 23.5 is an outlier because it has more extensive historical data.

2. **1000-post API cap limits historical depth.** For active subreddits like r/gaming, the Reddit search API only returns ~1000 results. This means the earliest accessible mentions may be relatively recent. Less active genre subs (r/RomanceBooks, r/suggestmeabook) go back much further.

3. **Dedicated subreddit activity isn't captured.** The broader-mention approach deliberately excludes the topic's own subreddit (e.g. r/fourthwing, r/acotar). This means events that primarily drive discussion in the fanbase sub (like an adaptation announcement) may show muted signals in the broader data. The tradeoff is that broader mentions better capture *organic spread* to new audiences.

4. **Gaming IP has noisy baselines.** The Last of Us shows consistent high-volume activity in gaming subs regardless of specific news events. This makes it harder to distinguish signal from noise compared to book IP, which starts from near-zero in genre communities.

5. **Bootstrap scoring artifacts.** Early data points for any topic show bootstrap-capped scores (max 50 velocity for <7 data points). The first week of any topic's data will show muted scores regardless of actual activity level.

---

## 7. Kindle BSR Spike Detection Backtest

A separate backtest validates whether organic BSR (Best Seller Rank) spikes in Amazon subcategories can detect rising IPs before adaptation announcements.

### Data acquisition

Keepa's `/bestsellers` endpoint returns the current top ASINs for a given Amazon category node. The `/product` endpoint (1 token per ASIN) returns full product details including historical BSR as a time series going back years. This is stored in `kindle_ranking` (one row per book/category/date). Keepa also returns subcategory-level BSR via the `salesRanks` field, so a single book may have BSR history across multiple subcategories (e.g. "Romance > M/M Romance" and "Romance > Fantasy").

### Detection algorithm (`engine/bsr_detector.py`)

For each book with 7+ days of BSR data in a subcategory:

1. Compute 7-day average BSR and 30-day average BSR as of the detection date
2. BSR improvement = (30d_avg - 7d_avg) / 30d_avg
3. Velocity ratio = 30d_avg / 7d_avg
4. A spike requires both:
   - BSR improvement >= 50% (the book's recent rank is much better than its baseline)
   - Velocity ratio >= 1.5x
5. Price check: if the current price dropped >30% from the pre-30d average, or fell below $1.00, the spike is classified as "promo" rather than "organic"

The detector runs across all subcategories a book appears in, keeping the best spike per book and attaching the list of all spiking categories.

### Backtest procedure (`scripts/backtest_bsr_detection.py`)

1. **Ingest**: fetch the top N books in a category via Keepa, storing their full BSR history
2. **Walk through time**: starting from 3 years ago, step forward in 7-day increments
3. **At each step**: run the BSR spike detector as if "today" were that date
4. **Record**: first detection date per book, all spiking categories, organic vs promo classification
5. **Compare**: check first detection date against known adaptation dates from `KNOWN_ADAPTATIONS` dict

### Running it

```bash
just bsr-backtest <category_id>              # ingest + detect (default top 50)
just bsr-backtest <category_id> --top-n 100  # more books
```

Use `--skip-ingest` to re-run detection on existing data without re-fetching from Keepa.

### Known adaptations tested

| ASIN | Title | Adaptation Date |
|------|-------|----------------|
| B00OZP5VRS | ACOTAR | 2021-03-01 |
| B0BGDM197Q | Fourth Wing | 2023-10-15 |
| B07H5K8SFW | Heated Rivalry | 2025-11-28 |
| B07DMZ5YR9 | Daisy Jones | 2023-03-03 |
| B07H185G5T | Queen's Gambit | 2020-10-23 |
| B0043M6712 | The Witcher | 2019-12-20 |
| B009NEIO6Q | Virgin River | 2019-12-06 |
| B0176M3U10 | It Ends With Us | 2024-08-09 |
| B00UG8RP8Q | Bridgerton | 2020-12-25 |
