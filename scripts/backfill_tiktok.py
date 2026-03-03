import argparse
import logging
import time
from datetime import date

from config.settings import ENSEMBLEDATA_API_TOKEN
from db.connection import execute_query
from engine.book_extractor import extract_books_from_posts, upsert_book_mentions
from sources.tiktok import (
    _upsert_daily,
    _upsert_posts,
    aggregate_posts_by_date,
    fetch_hashtag_posts,
)

logger = logging.getLogger(__name__)


def backfill_group(group, max_cursor=None):
    group_id = group["id"]
    total_rows = 0
    all_posts = []
    seen_keys = set()

    for hashtag in group["hashtags"]:
        print(f"  Backfilling #{hashtag} (30 days) ...")
        try:
            posts, _ = fetch_hashtag_posts(hashtag, days=30, max_cursor=max_cursor)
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

        _upsert_posts(group_id, hashtag, deduped, date.today())
        all_posts.extend(deduped)
        print(f"    {len(deduped)} posts -> {len(daily)} daily rows")
        time.sleep(2)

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
        description="Backfill TikTok hashtag data (30 days)"
    )
    parser.add_argument(
        "--group-id",
        type=int,
        required=True,
        help="tiktok_hashtag_group.id to backfill",
    )
    parser.add_argument(
        "--max-cursor",
        type=int,
        default=200,
        help="Max cursor depth (controls cost: \
            depth/10 = units per hashtag). Default 200 = 20 units/hashtag.",
    )
    args = parser.parse_args()

    rows = execute_query(
        "SELECT id, name, hashtags FROM tiktok_hashtag_group WHERE id = %s",
        [args.group_id],
    )
    if not rows:
        print(f"Group ID {args.group_id} not found")
        raise SystemExit(1)

    g = rows[0]
    print(f"Backfilling group: {g['name']} (hashtags: {g['hashtags']})")
    total = backfill_group(g, max_cursor=args.max_cursor)
    print(f"\nDone. {total} daily rows stored for '{g['name']}'.")
