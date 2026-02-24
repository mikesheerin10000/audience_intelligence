import argparse
import json
import logging
import re
import time
from collections import defaultdict
from datetime import date, datetime

import requests

from db.connection import execute_write

logger = logging.getLogger(__name__)

UPSERT_SQL = """
    INSERT INTO signal_snapshot
        (topic_id, source, metric_name, metric_value, metadata, snapshot_date)
    VALUES (%s, %s, %s, %s, %s::jsonb, %s)
    ON CONFLICT (topic_id, source, metric_name, snapshot_date)
    DO UPDATE SET
        metric_value = EXCLUDED.metric_value,
        metadata     = EXCLUDED.metadata,
        captured_at  = NOW()
"""

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
DELAY = 2.5
MAX_PAGES = 99
MAX_RETRIES = 3

TOPIC_BOOKS = {
    636: {
        "book_id": "41735449",
        "title": "Heated Rivalry",
        "label": "Heated Rivalry",
    },
    637: {
        "book_id": "61431922",
        "title": "Fourth Wing",
        "label": "Fourth Wing",
    },
    638: {
        "book_id": "50659467",
        "title": "A Court of Thorns and Roses",
        "label": "ACOTAR",
    },
    # 639 = The Last of Us (video game, no Goodreads entry)
    640: {
        "book_id": "40597810",
        "title": "Daisy Jones & The Six",
        "label": "Daisy Jones",
    },
    641: {
        "book_id": "62022",
        "title": "The Queen's Gambit",
        "label": "Queen's Gambit",
    },
    642: {
        "book_id": "40603587",
        "title": "The Last Wish",
        "label": "The Witcher",
    },
    643: {
        "book_id": "30753841",
        "title": "Salt Fat Acid Heat",
        "label": "Salt Fat Acid Heat",
    },
    644: {
        "book_id": "40712502",
        "title": "The Home Edit",
        "label": "The Home Edit",
    },
    645: {
        "book_id": "184850",
        "title": "Virgin River",
        "label": "Virgin River",
    },
    646: {
        "book_id": "27362503",
        "title": "It Ends With Us",
        "label": "It Ends With Us",
    },
    647: {
        "book_id": "110391",
        "title": "The Duke and I",
        "label": "Bridgerton",
    },
}

REVIEWS_URL = "https://www.goodreads.com/book/reviews/{book_id}"
BOOK_URL = "https://www.goodreads.com/book/show/{book_id}"
DATE_PATTERN = re.compile(r'(\w{3} \d{1,2}, \d{4})')
MONTH_NAMES = {"Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"}


def parse_review_date(date_str):
    try:
        return datetime.strptime(date_str, "%b %d, %Y").date()
    except ValueError:
        return None


def make_session(book_id):
    session = requests.Session()
    session.headers.update({"User-Agent": UA})
    book_url = BOOK_URL.format(book_id=book_id)
    session.get(book_url, timeout=30)
    time.sleep(1)
    return session


def fetch_book_stats(session, book_id):
    url = BOOK_URL.format(book_id=book_id)
    resp = session.get(url, timeout=30)
    resp.raise_for_status()

    stats = {}
    ld_match = re.search(r'<script type="application/ld\+json">(.*?)</script>', resp.text, re.DOTALL)
    if ld_match:
        try:
            ld = json.loads(ld_match.group(1))
            ar = ld.get("aggregateRating", {})
            stats["total_ratings"] = ar.get("ratingCount", 0)
            stats["total_reviews"] = ar.get("reviewCount", 0)
            stats["avg_rating"] = ar.get("ratingValue", 0)
        except (json.JSONDecodeError, KeyError):
            pass

    next_match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.DOTALL)
    if next_match:
        try:
            data = json.loads(next_match.group(1))
            apollo = data.get("props", {}).get("pageProps", {}).get("apolloState", {})
            for key, val in apollo.items():
                if key.startswith("Work:") and isinstance(val, dict) and "stats" in val:
                    ws = val["stats"]
                    stats["total_ratings"] = ws.get("ratingsCount", stats.get("total_ratings", 0))
                    stats["total_reviews"] = ws.get("textReviewsCount", stats.get("total_reviews", 0))
                    stats["avg_rating"] = ws.get("averageRating", stats.get("avg_rating", 0))
                    stats["ratings_dist"] = ws.get("ratingsCountDist", [])
                    break
        except (json.JSONDecodeError, KeyError):
            pass

    return stats


def fetch_review_dates(session, book_id, page, sort="oldest", rating=None):
    url = REVIEWS_URL.format(book_id=book_id)
    params = {"text_only": "true", "sort": sort, "page": str(page)}
    if rating:
        params["rating"] = str(rating)
    ajax_headers = {
        "Accept": "*/*",
        "X-Requested-With": "XMLHttpRequest",
        "Referer": BOOK_URL.format(book_id=book_id),
    }

    for attempt in range(MAX_RETRIES):
        try:
            resp = session.get(url, params=params, headers=ajax_headers, timeout=30)
            if resp.status_code == 429:
                wait = 30 * (attempt + 1)
                logger.warning("Rate limited, waiting %ds", wait)
                time.sleep(wait)
                continue
            if resp.status_code == 406:
                logger.warning("406 on page %d (attempt %d), retrying", page, attempt + 1)
                time.sleep(10 * (attempt + 1))
                continue
            resp.raise_for_status()

            text = resp.text.encode().decode("unicode_escape", errors="ignore")
            raw_dates = DATE_PATTERN.findall(text)
            dates = []
            for d in raw_dates:
                if d[:3] in MONTH_NAMES:
                    parsed = parse_review_date(d)
                    if parsed and parsed.year >= 2005:
                        dates.append(parsed)
            return dates

        except requests.exceptions.Timeout:
            logger.warning("Timeout on page %d (attempt %d)", page, attempt + 1)
            time.sleep(10 * (attempt + 1))
        except requests.exceptions.RequestException as e:
            logger.warning("Request error on page %d: %s", page, e)
            time.sleep(10 * (attempt + 1))

    return []


def scrape_reviews(session, book_id, sort, label):
    all_dates = []

    for rating in [5, 4, 3, 2, 1]:
        empty_streak = 0
        rating_dates = 0
        for page in range(1, MAX_PAGES + 1):
            dates = fetch_review_dates(session, book_id, page, sort, rating=rating)
            if not dates:
                empty_streak += 1
                if empty_streak >= 3:
                    break
                time.sleep(DELAY)
                continue
            empty_streak = 0
            all_dates.extend(dates)
            rating_dates += len(dates)
            time.sleep(DELAY)
        logger.info("  [%s] %d-star: %d dates", sort, rating, rating_dates)

    logger.info("  [%s] %d total dates across all ratings", sort, len(all_dates))
    return all_dates


def backfill_topic(topic_id, cfg):
    book_id = cfg["book_id"]
    logger.info("Fetching book stats for %s (book_id=%s)", cfg["label"], book_id)

    session = make_session(book_id)
    stats = fetch_book_stats(session, book_id)
    total_reviews = stats.get("total_reviews", 0)
    total_ratings = stats.get("total_ratings", 0)
    avg_rating = stats.get("avg_rating", 0)
    logger.info("  Total ratings: %s, text reviews: %s, avg: %s",
                f"{total_ratings:,}", f"{total_reviews:,}", avg_rating)

    today = date.today()
    for metric, value in [
        ("total_ratings", float(total_ratings)),
        ("total_reviews", float(total_reviews)),
        ("avg_rating", float(avg_rating)),
    ]:
        meta = json.dumps({"book_id": book_id, "title": cfg["title"]})
        execute_write(UPSERT_SQL, (
            topic_id, "goodreads", metric, value, meta, today,
        ))

    logger.info("  Scraping oldest reviews...")
    oldest_dates = scrape_reviews(session, book_id, "oldest", cfg["label"])

    time.sleep(3)

    logger.info("  Scraping newest reviews...")
    newest_dates = scrape_reviews(session, book_id, "newest", cfg["label"])

    all_dates = oldest_dates + newest_dates

    if not all_dates:
        logger.warning("  No review dates found for %s", cfg["label"])
        return 0

    logger.info("  Combined: %d dates (oldest: %s, newest: %s)",
                len(all_dates), min(all_dates), max(all_dates))

    monthly = defaultdict(int)
    for d in all_dates:
        key = date(d.year, d.month, 1)
        monthly[key] += 1

    months_stored = 0
    meta = json.dumps({
        "book_id": book_id,
        "title": cfg["title"],
        "total_ratings": total_ratings,
        "total_reviews": total_reviews,
        "sampled_dates": len(all_dates),
        "source_api": "goodreads_scrape",
    })

    for month_start in sorted(monthly):
        count = monthly[month_start]
        snapshot_date = date(month_start.year, month_start.month, 28)
        execute_write(UPSERT_SQL, (
            topic_id, "goodreads", "new_reviews_sampled",
            float(count), meta, snapshot_date,
        ))
        months_stored += 1

    logger.info("  Stored %d months of review data for %s", months_stored, cfg["label"])
    return months_stored


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = argparse.ArgumentParser(description="Backfill Goodreads review timeline")
    parser.add_argument("--topic-id", type=int, help="Single topic ID")
    parser.add_argument("--all", action="store_true", help="All book-based backtest topics (excludes TLOU)")
    parser.add_argument("--config-json", type=str, help="JSON config override (e.g. from source_config)")
    args = parser.parse_args()

    if not args.topic_id and not args.all:
        parser.error("Provide --topic-id or --all")

    if args.config_json:
        cfg = json.loads(args.config_json)
        if "label" not in cfg:
            cfg["label"] = f"Topic {args.topic_id}"
        targets = {args.topic_id: cfg}
    elif args.all:
        targets = TOPIC_BOOKS
    else:
        targets = {args.topic_id: TOPIC_BOOKS[args.topic_id]}
    total = 0

    for tid, cfg in targets.items():
        print(f"\n--- {cfg['label']} (topic {tid}, book {cfg['book_id']}) ---")
        count = backfill_topic(tid, cfg)
        print(f"  Stored {count} months of data")
        total += count
        time.sleep(5)

    print(f"\nDone. Stored {total} total monthly data points across {len(targets)} topics.")
    print("Note: Review counts are sampled (first + last ~3000 text reviews).")
    print("For small books this covers most reviews; for large books it captures")
    print("the early fandom formation period and recent activity.")
