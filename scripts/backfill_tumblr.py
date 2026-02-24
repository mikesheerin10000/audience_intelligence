import argparse
import json
import logging
import time
from collections import defaultdict
from datetime import date, datetime, timezone

import requests

from config.settings import TUMBLR_API_KEY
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

TAGGED_URL = "https://api.tumblr.com/v2/tagged"
DELAY = 3.6  # 1000 req/hr = 1 per 3.6s
MAX_RETRIES = 3
MAX_EMPTY = 5

TOPIC_TAGS = {
    636: {
        "tags": ["heated rivalry", "heated rivalry book", "game changers rachel reid"],
        "label": "Heated Rivalry",
        "start_year": 2019,
    },
    637: {
        "tags": ["fourth wing", "fourth wing book", "the empyrean"],
        "label": "Fourth Wing",
        "start_year": 2023,
    },
    638: {
        "tags": ["acotar", "a court of thorns and roses"],
        "label": "ACOTAR",
        "start_year": 2015,
    },
    639: {
        "tags": ["the last of us", "tlou"],
        "label": "The Last of Us",
        "start_year": 2013,
    },
    640: {
        "tags": ["daisy jones and the six", "daisy jones"],
        "label": "Daisy Jones",
        "start_year": 2019,
    },
    641: {
        "tags": ["the queens gambit", "queens gambit"],
        "label": "Queen's Gambit",
        "start_year": 2020,
    },
    642: {
        "tags": ["the witcher", "witcher"],
        "label": "The Witcher",
        "start_year": 2015,
    },
    643: {
        "tags": ["salt fat acid heat"],
        "label": "Salt Fat Acid Heat",
        "start_year": 2017,
    },
    645: {
        "tags": ["virgin river"],
        "label": "Virgin River",
        "start_year": 2019,
    },
    646: {
        "tags": ["it ends with us", "colleen hoover"],
        "label": "It Ends With Us",
        "start_year": 2016,
    },
    647: {
        "tags": ["bridgerton", "bridgerton netflix"],
        "label": "Bridgerton",
        "start_year": 2020,
    },
}


def fetch_tagged(tag, before=None):
    params = {
        "tag": tag,
        "api_key": TUMBLR_API_KEY,
        "limit": 20,
    }
    if before:
        params["before"] = int(before)

    for attempt in range(MAX_RETRIES):
        try:
            resp = requests.get(TAGGED_URL, params=params, timeout=30)
            if resp.status_code == 429:
                wait = 60 * (attempt + 1)
                logger.warning("Rate limited, sleeping %ds...", wait)
                time.sleep(wait)
                continue
            resp.raise_for_status()
            return resp.json().get("response", [])
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            wait = 15 * (attempt + 1)
            logger.warning("Request error (attempt %d/%d): %s. Retrying in %ds...",
                           attempt + 1, MAX_RETRIES, type(e).__name__, wait)
            time.sleep(wait)

    logger.warning("Failed after %d retries for tag='%s' before=%s", MAX_RETRIES, tag, before)
    return []


def store_daily(topic_id, daily_counts, daily_notes, tags, total_posts):
    if not daily_counts:
        return 0
    meta = json.dumps({
        "tags": tags,
        "source_api": "tumblr_v2_tagged",
        "total_original_posts": total_posts,
    })
    rows = 0
    for d in sorted(daily_counts):
        execute_write(UPSERT_SQL, (
            topic_id, "tumblr", "posts_per_day",
            float(daily_counts[d]), meta, d,
        ))
        if daily_notes.get(d, 0) > 0:
            execute_write(UPSERT_SQL, (
                topic_id, "tumblr", "notes_per_day",
                float(daily_notes[d]), meta, d,
            ))
        rows += 1
    return rows


def crawl_tag(tag, start_year, topic_id, end_year=None):
    cutoff = datetime(start_year, 1, 1, tzinfo=timezone.utc).timestamp()
    end_ts = datetime(end_year + 1, 1, 1, tzinfo=timezone.utc).timestamp() if end_year else None
    daily_counts = defaultdict(int)
    daily_notes = defaultdict(int)
    before = end_ts  # start crawling backwards from end_year, not from now
    empty_streak = 0
    total_posts = 0
    last_flush = 0

    while True:
        posts = fetch_tagged(tag, before)
        if not posts:
            empty_streak += 1
            if empty_streak >= MAX_EMPTY:
                break
            if before:
                before = before - 86400 * 30
                if before < cutoff:
                    break
            else:
                break
            time.sleep(DELAY)
            continue

        empty_streak = 0
        reached_cutoff = False
        for post in posts:
            ts = post.get("timestamp", 0)
            if ts < cutoff:
                reached_cutoff = True
                continue
            d = datetime.fromtimestamp(ts, tz=timezone.utc).date()
            daily_counts[d] += 1
            daily_notes[d] += post.get("note_count", 0)
            total_posts += 1

        oldest_ts = min(p.get("timestamp", 0) for p in posts)

        if total_posts % 500 == 0:
            oldest_date = datetime.fromtimestamp(oldest_ts, tz=timezone.utc).date()
            logger.info("    [%s] %d posts so far, reached %s", tag, total_posts, oldest_date)

        # Flush to DB every 2000 posts so progress isn't lost on crash
        if total_posts - last_flush >= 2000:
            rows = store_daily(topic_id, daily_counts, daily_notes, [tag], total_posts)
            logger.info("    [%s] Flushed %d days to DB (%d posts so far)", tag, rows, total_posts)
            last_flush = total_posts

        if reached_cutoff or oldest_ts <= cutoff:
            break
        before = oldest_ts - 1

        time.sleep(DELAY)

    return daily_counts, daily_notes, total_posts


def backfill_topic(topic_id, cfg, end_year=None):
    combined_daily = defaultdict(int)
    combined_notes = defaultdict(int)
    all_tags = []
    grand_total = 0

    for tag in cfg["tags"]:
        end_label = f" to {end_year}" if end_year else ""
        logger.info("Crawling tag '%s' back to %d%s...", tag, cfg["start_year"], end_label)
        daily, notes, count = crawl_tag(tag, cfg["start_year"], topic_id, end_year=end_year)
        logger.info("  Tag '%s': %d original posts, %d unique days",
                     tag, count, len(daily))
        all_tags.append(tag)
        grand_total += count
        for d, c in daily.items():
            combined_daily[d] += c
        for d, n in notes.items():
            combined_notes[d] += n

    if not combined_daily:
        logger.warning("No Tumblr data for topic %d (%s)", topic_id, cfg["label"])
        return 0

    rows = store_daily(topic_id, combined_daily, combined_notes, all_tags, grand_total)
    logger.info("Stored %d days of Tumblr data for topic %d (%s) (%d total posts)",
                rows, topic_id, cfg["label"], grand_total)
    return rows


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    if not TUMBLR_API_KEY:
        print("TUMBLR_API_KEY not set in environment")
        raise SystemExit(1)

    parser = argparse.ArgumentParser(description="Backfill Tumblr tag activity via API v2")
    parser.add_argument("--topic-id", type=int, help="Single topic ID")
    parser.add_argument("--all", action="store_true", help="All backtest topics")
    parser.add_argument("--end-year", type=int, help="Crawl backwards starting from this year (default: current year)")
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
        targets = TOPIC_TAGS
    else:
        targets = {args.topic_id: TOPIC_TAGS[args.topic_id]}
    total = 0

    for tid, cfg in targets.items():
        print(f"\n--- {cfg['label']} (topic {tid}) ---")
        print(f"  Tags: {cfg['tags']}, from {cfg['start_year']}")
        count = backfill_topic(tid, cfg, end_year=args.end_year)
        print(f"  Stored {count} days of data")
        total += count

    print(f"\nDone. Stored {total} total daily data points across {len(targets)} topics.")
