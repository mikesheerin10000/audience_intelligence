import argparse
import logging
import time
from datetime import date

from config.settings import ENSEMBLEDATA_API_TOKEN
from db.connection import execute_query
from sources.instagram import (
    _already_fetched_today,
    _keyword_already_fetched_today,
    _upsert_daily,
    _upsert_keyword_daily,
    aggregate_posts_by_date,
    fetch_hashtag_recent_posts,
    fetch_keyword_posts,
    fetch_user_posts,
    _extract_hashtag_metrics,
    _normalize_post,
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


def scan_group(group, skip_fetched=True):
    today = date.today()
    group_id = group["id"]
    name = group["name"]

    if skip_fetched and _already_fetched_today(group_id, today):
        print(f"  '{name}' already fetched today, skipping")
        return 0

    total_rows = 0

    for hashtag in group["hashtags"]:
        print(f"  Searching IG #{hashtag} ...")
        try:
            search_data = fetch_hashtag_recent_posts(hashtag)
            metrics = _extract_hashtag_metrics(hashtag, search_data)

            if metrics and metrics.get("media_count"):
                stats = {
                    "post_count": 1,
                    "total_likes": 0,
                    "total_comments": 0,
                    "unique_creators": 0,
                    "avg_likes": 0,
                    "avg_comments": 0,
                    "media_count": metrics["media_count"],
                }
                _upsert_daily(group_id, hashtag, stats, today)
                total_rows += 1
                print(f"    #{hashtag}: media_count={metrics['media_count']}")
            else:
                # Try to get user posts from search results instead
                user_posts = []
                for item in search_data:
                    user = item.get("user", {})
                    user_id = user.get("pk")
                    if user_id:
                        try:
                            posts = fetch_user_posts(user_id, depth=1)
                            user_posts.extend([_normalize_post(p) for p in posts])
                        except Exception:
                            pass
                        if len(user_posts) >= 20:
                            break
                        time.sleep(0.5)

                if user_posts:
                    daily = aggregate_posts_by_date(user_posts)
                    for dt, day_stats in daily.items():
                        _upsert_daily(group_id, hashtag, day_stats, dt)
                        total_rows += 1
                    print(
                        f"    #{hashtag}: {len(user_posts)} posts -> {len(daily)} daily rows"
                    )
                else:
                    print(f"    #{hashtag}: no data found")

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
            users_found = 0
            for item in results:
                user = item.get("user", {})
                if user.get("username"):
                    users_found += 1
            stats = {
                "post_count": len(results),
                "total_likes": 0,
                "total_comments": 0,
                "unique_creators": users_found,
                "avg_likes": 0,
                "avg_comments": 0,
            }
            _upsert_keyword_daily(topic_id, keyword, stats, today)
            print(f"    {len(results)} results, {users_found} users")
        else:
            print("    No results")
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
        for g in groups:
            print(f"\n== {g['name']} ==")
            rows = scan_group(g)
            grand_total += rows
            time.sleep(2)

        print("\n--- Keyword search pass ---")
        for g in groups:
            scan_keywords(g)
            time.sleep(1)

        print(f"\nDone. {grand_total} total daily rows across {len(groups)} groups.")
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
        total = scan_group(g, skip_fetched=False)
        scan_keywords(g)
        print(f"\nDone. {total} daily rows stored.")
