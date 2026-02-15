# Data Sources and Costs

Cost estimates and integration notes for each data source, aimed at a production system running daily monitoring of ~50 topics.

---

## Reddit -- $0/month

**Current approach:** Unauthenticated public JSON API (`reddit.com/r/{sub}/search.json`). No API key needed. Rate limited to ~30 req/min.

**Production approach:**

| Component | Cost | What it does |
|-----------|------|-------------|
| [Reddit OAuth API](https://support.reddithelp.com/hc/en-us/articles/16160319875092-Reddit-Data-API-Wiki) (free tier) | $0 | 100 req/min. Daily monitoring of 50 topics across 10 subs = ~500 requests/day, well within 10,000/month cap. |
| [Arctic Shift](https://arctic-shift.photon-reddit.com/) (historical backfills) | $0 | Complete Reddit data dumps going back years. Replaces the search API's 1000-result cap for historical data. No rate limits on downloads. |

**Integration effort:** OAuth is a config change in `sources/reddit.py`. Arctic Shift would be a new backfill script that reads from downloaded data dumps instead of hitting the search API.

**Caveat:** Reddit's free tier is [technically restricted to non-commercial use](https://autogpt.net/how-reddit-api-pricing-works/). Enterprise/commercial access requires contacting Reddit sales, and pricing reportedly starts in the thousands/month. At proof-of-concept stage this doesn't matter, but it's worth flagging for later.

---

## Google Trends -- $0 to $75/month

**Current approach:** `pytrends` (unofficial scraper). Free but unreliable -- Google rate-limits aggressively with IP-level 429 blocks that persist for hours/days.

**Production options:**

| Option | Cost | Reliability | Notes |
|--------|------|------------|-------|
| [Google official Trends API (alpha)](https://developers.google.com/search/blog/2025/07/trends-api) | $0 (if accepted) | High | Launched Jul 2025, still alpha with limited access. ~5 queries/day at daily resolution (10,000 data points/day quota). Requires Google Cloud auth. Apply at [developers.google.com/search/apis/trends](https://developers.google.com/search/apis/trends). |
| [SerpApi](https://serpapi.com/pricing) Google Trends endpoint | $75/month (5,000 searches) | High | Each GT query = 1 search. 50 topics x 1 query/day x 30 days = 1,500 searches/month -- fits in the $75 tier. Handles proxy rotation and rate limiting. |
| pytrends + [residential proxies](https://www.searchcans.com/blog/serp-api-pricing-index-2026/) | ~$10-15/month | Medium | Bright Data, Oxylabs, or SmartProxy rotate IPs per request. pytrends supports proxies natively. Works but needs retry logic and will still occasionally fail. |

**Recommendation:** Apply for the Google alpha (free). Use SerpApi ($75) as the reliable fallback. Keep pytrends + proxies as the budget option.

**Integration effort:** SerpApi is a drop-in replacement -- same data, different HTTP endpoint. Would require a new function in `sources/google_trends.py` but no schema changes.

---

## Kindle / Amazon Bestsellers -- $15 to $54/month

**Current approach:** [Rainforest API](https://trajectdata.com/ecommerce/rainforest-api/) fetches Amazon Kindle Store bestseller rankings. Already integrated in `sources/kindle.py`.

**Production options:**

| Option | Cost | What you get |
|--------|------|-------------|
| [Rainforest API](https://trajectdata.com/ecommerce/rainforest-api/) | $15/month (1,000 requests) | Bestseller lists by category, product details, pricing. 30 categories x 1 request/day x 30 days = 900 requests/month. Fits the $15 tier. |
| [Keepa API](https://keepa.com/) | €49/month (~$54) for 20 tokens/min | Historical price + sales rank (BSR) tracking per ASIN. Can pull bestseller lists by category. Better historical data than Rainforest -- shows BSR trends over time, which is compelling for "this book was climbing the charts before the adaptation" narratives. |

**Recommendation:** Keep Rainforest at $15/month for daily bestseller snapshots. Add Keepa ($54) if we want historical BSR trends per book -- valuable for backtesting but not essential for daily monitoring.

**Integration effort:** Rainforest is already wired up. Keepa would be a new source module (`sources/keepa.py`) with its own token-based rate limiting.

---

## Other Sources Worth Knowing About

| Source | Cost | What it provides | Integration effort |
|--------|------|-----------------|-------------------|
| [NYT Books API](https://developer.nytimes.com/docs/books-product/1/overview) | Free (4,000 req/day) | NYT bestseller lists (fiction, nonfiction, by genre). Different signal than Kindle -- captures mainstream breakout rather than category-specific trends. | Low. REST API, returns JSON. New source module. |
| [Google Books API](https://developers.google.com/books) | Free | Book metadata (title, author, description, categories). Not sales data. | Low. Useful for enriching topic metadata, not signal detection. |
| Bookstat | ~$200+/month (dashboard only, no API) | Estimated ebook and audiobook unit sales across retailers. Gold standard for publishers. | High. No API -- would require manual data entry or scraping their dashboard. |
| YouTube Data API v3 | Free (10,000 units/day) | Video search, channel stats, trending. Already stubbed out in `sources/youtube.py` but disabled. | Low. Already partially built. |
| TikTok | No public API for trend data | BookTok, FoodTok, etc. trend data. Would need scraping or a third-party provider. | High. No reliable programmatic access. |

---

## Budget Scenarios

### $200/month (production target)

| Source | Cost |
|--------|------|
| Reddit (OAuth free tier + Arctic Shift) | $0 |
| Google Trends (SerpApi) | $75 |
| Kindle (Rainforest API) | $15 |
| Residential proxies (GT backup) | $10 |
| **Total** | **$100** |

Leaves $100/month headroom for Keepa ($54) if we want historical Kindle data, or upgrading SerpApi to the $150 tier (15,000 searches) for more GT queries.

### $1,000/month (proof-of-concept budget)

| Source | Cost |
|--------|------|
| Reddit (OAuth free tier + Arctic Shift) | $0 |
| Google Trends (SerpApi Production tier) | $150 |
| Kindle (Rainforest API) | $15 |
| Keepa API (historical BSR) | $54 |
| YouTube Data API | $0 |
| NYT Books API | $0 |
| Bookstat (if needed for publisher meetings) | $200 |
| **Total** | **$419** |

Well within budget with room to experiment.

---

## What's Ready Now vs. What Needs Building

| Source | Status | Data in DB? | Backtest data? |
|--------|--------|-------------|----------------|
| Reddit (broader mentions) | Working | Yes | 5 topics backtested |
| Reddit (subscriber tracking) | Working (daily only) | Yes (recent) | No historical |
| Google Trends | Blocked (pytrends 429) | Partial | Only if rate limit clears |
| Kindle (Rainforest) | Working | Yes | Recent only (no historical backfill) |
| YouTube | Disabled (needs API key) | Discovery rows only | No |
| NYT Books | Not built | No | No |
| Keepa | Not built | No | No |

---

## For Next Week's Meeting

1. **Kindle data is already live** -- Rainforest API is integrated and producing daily bestseller snapshots. This is the signal Mike asked about.
2. **Reddit data is already live** -- 5 topics backtested with real historical data, visible in the dashboard Backtests page.
3. **Google Trends is the gap** -- pytrends may clear its rate limit before the meeting, or sign up for SerpApi to guarantee access.
4. **Don't build new integrations yet** -- have the cost/integration plan ready to present. Build after the meeting based on feedback.
