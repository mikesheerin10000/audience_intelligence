import argparse
import logging
import time
from datetime import date

from config.settings import ENSEMBLEDATA_API_TOKEN
from db.connection import execute_query
from engine.book_extractor import extract_books_from_posts, upsert_book_mentions
from sources.tiktok import (
    _already_fetched_today,
    _upsert_daily,
    _upsert_posts,
    aggregate_posts_by_date,
    fetch_hashtag_posts,
)

logger = logging.getLogger(__name__)


def get_tracked_groups():
    return execute_query(
        "SELECT id, name, hashtags FROM tiktok_hashtag_group WHERE tracked = TRUE"
    )


def scan_group(group, skip_fetched=True):
    today = date.today()
    group_id = group["id"]
    name = group["name"]

    if skip_fetched and _already_fetched_today(group_id, today):
        print(f"  '{name}' already fetched today, skipping")
        return 0

    total_rows = 0
    all_posts = []
    seen_keys = set()

    for hashtag in group["hashtags"]:
        print(f"  Fetching #{hashtag} ...")
        try:
            posts, _ = fetch_hashtag_posts(hashtag, days=7)
        except Exception as e:
            print(f"    ERROR fetching #{hashtag}: {e}")
            continue

        deduped = []
        for p in posts:
            author = p.get("author") or {}
            author_id = author.get("uniqueId") or author.get("unique_id") or ""
            create_time = p.get("createTime") or p.get("create_time") or ""
            key = f"{author_id}:{create_time}"
            if key not in seen_keys:
                seen_keys.add(key)
                deduped.append(p)

        daily = aggregate_posts_by_date(deduped)
        for dt, stats in daily.items():
            _upsert_daily(group_id, hashtag, stats, dt)
            total_rows += 1

        _upsert_posts(group_id, hashtag, deduped, today)
        all_posts.extend(deduped)
        print(f"    {len(deduped)} posts -> {len(daily)} daily rows")
        time.sleep(1)

    if all_posts:
        print(f"  Extracting book titles from {len(all_posts)} posts...")
        try:
            extractions = extract_books_from_posts(all_posts)
            if extractions:
                upsert_book_mentions(group_id, extractions, all_posts)
                print(f"    {len(extractions)} book mentions extracted")
            else:
                print("    No book mentions found")
        except Exception as e:
            print(f"    Book extraction error: {e}")

    return total_rows


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    if not ENSEMBLEDATA_API_TOKEN:
        print("ENSEMBLEDATA_API_TOKEN not set in environment")
        raise SystemExit(1)

    parser = argparse.ArgumentParser(
        description="Scan TikTok hashtag groups via EnsembleData"
    )
    parser.add_argument("--all", action="store_true", help="Scan all tracked groups")
    parser.add_argument(
        "--group-id", type=int, help="Single tiktok_hashtag_group.id to scan"
    )
    args = parser.parse_args()

    if not args.all and not args.group_id:
        parser.error("Provide --all or --group-id")

    if args.all:
        groups = get_tracked_groups()
        if not groups:
            print("No tracked hashtag groups found.")
            raise SystemExit(1)
        print(f"Scanning {len(groups)} tracked groups...")
        grand_total = 0
        for g in groups:
            print(f"\n== {g['name']} ==")
            rows = scan_group(g)
            grand_total += rows
            time.sleep(2)
        print(f"\nDone. {grand_total} total daily rows across {len(groups)} groups.")
    else:
        rows = execute_query(
            "SELECT id, name, hashtags FROM tiktok_hashtag_group WHERE id = %s",
            [args.group_id],
        )
        if not rows:
            print(f"Group ID {args.group_id} not found")
            raise SystemExit(1)
        g = rows[0]
        print(f"Scanning group: {g['name']}")
        total = scan_group(g, skip_fetched=False)
        print(f"\nDone. {total} daily rows stored.")
