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

## Kindle / Amazon Bestsellers -- ~$20/month

**Current approach:** [Keepa API](https://keepa.com/) for both daily bestseller monitoring and historical BSR data. Integrated in `sources/kindle.py` (daily pipeline) and `scripts/scan_kindle_categories.py` (category scanning with full BSR history).

| Endpoint | Token cost | What it does |
|----------|-----------|-------------|
| `GET /bestsellers` | 0 tokens | Returns current top ASIN list for a category |
| `GET /product` | 1 token per ASIN | Full product details: title, author, KU status, BSR history (daily, going back years), subcategory BSR, ratings, reviews, price history |

**Monthly cost estimate:** 30 categories x ~50 ASINs x 30 days = ~45,000 tokens/month. At Keepa's rate of ~$20/month for the base plan, this fits comfortably.

**Why Keepa over Rainforest:** Keepa returns full historical BSR time series per ASIN, which powers the BSR spike detection backtest. Rainforest only returned current-day snapshots.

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
| Kindle / Keepa | $20 |
| Wikipedia, AO3, Goodreads, Tumblr | $0 |
| **Total** | **$95** |

### $1,000/month (proof-of-concept budget)

| Source | Cost |
|--------|------|
| Reddit (OAuth free tier + Arctic Shift) | $0 |
| Google Trends (SerpApi Production tier) | $150 |
| Kindle / Keepa | $20 |
| YouTube Data API | $0 |
| Wikipedia, AO3, Goodreads, Tumblr | $0 |
| NYT Books API | $0 |
| Bookstat (if needed for publisher meetings) | $200 |
| **Total** | **$370** |

---

## What's Ready Now vs. What Needs Building

| Source | Status | Data in DB? | Backtest data? |
|--------|--------|-------------|----------------|
| Reddit (broader mentions) | Working | Yes | 12 topics backtested |
| Reddit (subscriber tracking) | Working (daily only) | Yes (recent) | No historical |
| Google Trends | Working (SerpApi + pytrends) | Yes | 12 topics |
| Kindle / Keepa | Working | Yes | Historical BSR via Keepa |
| Wikipedia | Working | Yes | 12 topics (from Jul 2015) |
| YouTube | Working | Yes | 12 topics |
| AO3 | Working | Yes | 12 topics (monthly) |
| Goodreads | Working | Yes | 12 topics (monthly) |
| Tumblr | Working | Yes | 12 topics |
| NYT Books | Not built | No | No |

---

