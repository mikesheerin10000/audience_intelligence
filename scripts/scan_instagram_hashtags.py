import argparse
import logging
import time
from datetime import date

from ensembledata.api.errors import EDError

from config.settings import ENSEMBLEDATA_API_TOKEN
from db.connection import execute_query
from sources.instagram import (
    RATE_LIMIT_CODES,
    _already_fetched_today,
    _extract_hashtag_metrics,
    _keyword_already_fetched_today,
    _sample_posts_from_search,
    _upsert_daily,
    _upsert_keyword_daily,
    aggregate_posts_by_date,
    fetch_hashtag_recent_posts,
    fetch_keyword_posts,
)

logger = logging.getLogger(__name__)


def get_tracked_groups():
    return execute_query(
        "SELECT id, name, hashtags FROM instagram_hashtag_group WHERE tracked = TRUE"
    )


def get_tracked_groups_full():
    return execute_query(
        "SELECT id, name, hashtags, topic_id FROM instagram_hashtag_group WHERE tracked = TRUE"
    )


class RateLimited(Exception):
    pass


def scan_group(group, skip_fetched=True):
    today = date.today()
    group_id = group["id"]
    name = group["name"]

    if skip_fetched and _already_fetched_today(
        group_id, today, expected_hashtags=group["hashtags"]
    ):
        print(f"  '{name}' already fetched today, skipping")
        return 0

    total_rows = 0

    for hashtag in group["hashtags"]:
        print(f"  Searching IG #{hashtag} ...")
        try:
            search_data = fetch_hashtag_recent_posts(hashtag)
            ht_metrics = _extract_hashtag_metrics(hashtag, search_data)
            media_count = ht_metrics["media_count"] if ht_metrics else 0

            all_posts = _sample_posts_from_search(search_data)

            if all_posts:
                daily = aggregate_posts_by_date(all_posts)
                for dt, day_stats in daily.items():
                    day_stats["media_count"] = media_count
                    _upsert_daily(group_id, hashtag, day_stats, dt)
                    total_rows += 1
                print(
                    f"    #{hashtag}: media_count={media_count}, "
                    f"{len(all_posts)} posts -> {len(daily)} daily rows"
                )
            elif media_count:
                _upsert_daily(
                    group_id,
                    hashtag,
                    {
                        "media_count": media_count,
                        "post_count": 0,
                        "total_likes": 0,
                        "total_comments": 0,
                        "unique_creators": 0,
                        "avg_likes": 0,
                        "avg_comments": 0,
                    },
                    today,
                )
                total_rows += 1
                print(f"    #{hashtag}: media_count={media_count} (no post samples)")
            else:
                print(f"    #{hashtag}: no data found")

        except EDError as e:
            if e.status_code in RATE_LIMIT_CODES:
                print("    RATE LIMITED -- stopping scan early")
                raise RateLimited() from e
            print(f"    ERROR searching #{hashtag}: {e}")
        except Exception as e:
            print(f"    ERROR searching #{hashtag}: {e}")
        time.sleep(1)

    return total_rows


def scan_keywords(group):
    today = date.today()
    topic_id = group.get("topic_id")
    if not topic_id:
        return

    if _keyword_already_fetched_today(topic_id, today):
        print(f"  Keywords for topic_id={topic_id} already fetched today, skipping")
        return

    topic_rows = execute_query(
        "SELECT display_name FROM topic WHERE id = %s", [topic_id]
    )
    if not topic_rows:
        return

    keyword = topic_rows[0]["display_name"]
    print(f"  IG keyword search: '{keyword}' for topic_id={topic_id}")
    try:
        results = fetch_keyword_posts(keyword)
        if results:
            kw_posts = _sample_posts_from_search(results)
            if kw_posts:
                kw_daily = aggregate_posts_by_date(kw_posts)
                for dt, stats in kw_daily.items():
                    _upsert_keyword_daily(topic_id, keyword, stats, dt)
                print(f"    {len(kw_posts)} posts -> {len(kw_daily)} daily rows")
            else:
                users_found = sum(
                    1 for item in results if (item.get("user") or {}).get("username")
                )
                stats = {
                    "post_count": len(results),
                    "total_likes": 0,
                    "total_comments": 0,
                    "unique_creators": users_found,
                    "avg_likes": 0,
                    "avg_comments": 0,
                }
                _upsert_keyword_daily(topic_id, keyword, stats, today)
                print(f"    {len(results)} search results, {users_found} users")
        else:
            print("    No results")
    except EDError as e:
        if e.status_code in RATE_LIMIT_CODES:
            raise RateLimited() from e
        print(f"    Keyword search error: {e}")
    except Exception as e:
        print(f"    Keyword search error: {e}")


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    if not ENSEMBLEDATA_API_TOKEN:
        print("ENSEMBLEDATA_API_TOKEN not set in environment")
        raise SystemExit(1)

    parser = argparse.ArgumentParser(
        description="Scan Instagram hashtag groups via EnsembleData"
    )
    parser.add_argument("--all", action="store_true", help="Scan all tracked groups")
    parser.add_argument(
        "--group-id", type=int, help="Single instagram_hashtag_group.id to scan"
    )
    args = parser.parse_args()

    if not args.all and not args.group_id:
        parser.error("Provide --all or --group-id")

    if args.all:
        groups = get_tracked_groups_full()
        if not groups:
            print("No tracked Instagram hashtag groups found.")
            raise SystemExit(1)
        print(f"Scanning {len(groups)} tracked IG groups...")
        grand_total = 0
        rate_limited = False
        for g in groups:
            print(f"\n== {g['name']} ==")
            try:
                rows = scan_group(g)
                grand_total += rows
            except RateLimited:
                rate_limited = True
                break
            time.sleep(2)

        if not rate_limited:
            print("\n--- Keyword search pass ---")
            for g in groups:
                try:
                    scan_keywords(g)
                except RateLimited:
                    rate_limited = True
                    break
                time.sleep(1)

        print(f"\nDone. {grand_total} total daily rows across {len(groups)} groups.")
        if rate_limited:
            print("WARNING: Scan stopped early due to EnsembleData daily rate limit.")
    else:
        rows = execute_query(
            "SELECT id, name, hashtags, topic_id FROM instagram_hashtag_group WHERE id = %s",
            [args.group_id],
        )
        if not rows:
            print(f"Group ID {args.group_id} not found")
            raise SystemExit(1)
        g = rows[0]
        print(f"Scanning IG group: {g['name']}")
        total = 0
        try:
            total = scan_group(g, skip_fetched=False)
            scan_keywords(g)
        except RateLimited:
            print("WARNING: Scan stopped early due to EnsembleData daily rate limit.")
        print(f"\nDone. {total} daily rows stored.")
