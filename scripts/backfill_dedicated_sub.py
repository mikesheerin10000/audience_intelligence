import argparse
import heapq
import json
import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from db.connection import execute_write
from scripts.common import UPSERT_SQL
from sources.reddit import RedditSource

logger = logging.getLogger(__name__)

TOP_N = 5


def _safe_int(val, default=0):
    try:
        return int(val)
    except (TypeError, ValueError, OverflowError):
        try:
            return int(float(val))
        except (TypeError, ValueError, OverflowError):
            return default


def _get_top_posts(posts, n=TOP_N):
    scored = heapq.nlargest(n, posts, key=lambda p: _safe_int(p.get("score")))
    return [
        {
            "title": (p.get("title") or "")[:200],
            "permalink": p.get("permalink") or "",
            "subreddit": p.get("subreddit") or "",
            "score": _safe_int(p.get("score")),
            "num_comments": _safe_int(p.get("num_comments")),
        }
        for p in scored
    ]


TOPIC_SUBS = {
    636: ["heatedrivalry", "HeatedRivalryTVShow"],
    637: ["fourthwing", "EmpyreanSeries"],
    638: ["acotar"],
    639: ["thelastofus"],
    640: ["DaisyJonesAndTheSix"],
    641: ["queensgambit"],
    642: ["witcher", "netflixwitcher"],
}


def fetch_all_posts(
    reddit: RedditSource, subreddit: str, max_pages: int = 10
) -> list[dict]:
    posts = []
    after = None
    for page in range(max_pages):
        params = {"limit": 100, "sort": "new"}
        if after:
            params["after"] = after
        data = reddit._get_json(f"/r/{subreddit}/new.json", params=params)
        if not data or "data" not in data:
            break
        children = data["data"].get("children", [])
        if not children:
            break
        for child in children:
            if child.get("kind") == "t3":
                posts.append(child["data"])
        after = data["data"].get("after")
        if not after:
            break
        logger.info(
            "  r/%s page %d: %d posts (after=%s)",
            subreddit,
            page + 1,
            len(posts),
            after[:20] if after else "",
        )
    logger.info("Fetched %d posts from r/%s", len(posts), subreddit)
    return posts


def backfill_dedicated(topic_id: int, subreddits: list[str]):
    reddit = RedditSource()
    all_posts = {}

    for sub in subreddits:
        logger.info("Fetching r/%s listing...", sub)
        posts = fetch_all_posts(reddit, sub)
        for p in posts:
            post_id = p.get("id") or p.get("name")
            if post_id and post_id not in all_posts:
                all_posts[post_id] = p

    logger.info("Total unique posts across dedicated subs: %d", len(all_posts))

    daily = defaultdict(
        lambda: {"post_count": 0, "comment_sum": 0, "score_sum": 0, "posts": []}
    )
    for p in all_posts.values():
        created_utc = p.get("created_utc")
        if not created_utc:
            continue
        dt = datetime.fromtimestamp(created_utc, tz=timezone.utc).date()
        day = daily[dt]
        day["post_count"] += 1
        day["comment_sum"] += p.get("num_comments", 0)
        day["score_sum"] += p.get("score", 0)
        day["posts"].append(p)

    if not daily:
        logger.warning("No posts with timestamps found")
        return 0, None, None

    sorted_dates = sorted(daily.keys())
    min_date = sorted_dates[0]
    max_date = sorted_dates[-1]
    logger.info(
        "Date range: %s to %s (%d days with posts)",
        min_date,
        max_date,
        len(sorted_dates),
    )

    rows_stored = 0
    current = min_date
    while current <= max_date:
        window_start = current - timedelta(days=6)
        window_posts = 0
        window_comments = 0
        window_score = 0
        for d in range(7):
            check_date = window_start + timedelta(days=d)
            if check_date in daily:
                window_posts += daily[check_date]["post_count"]
                window_comments += daily[check_date]["comment_sum"]
                window_score += daily[check_date]["score_sum"]

        posts_per_day = round(window_posts / 7.0, 4)
        comments_per_post = (
            round(window_comments / window_posts, 4) if window_posts > 0 else 0.0
        )
        score_per_post = (
            round(window_score / window_posts, 4) if window_posts > 0 else 0.0
        )

        window_all_posts = []
        for d in range(7):
            check_date = window_start + timedelta(days=d)
            if check_date in daily:
                window_all_posts.extend(daily[check_date]["posts"])
        top_posts = _get_top_posts(window_all_posts)

        base_meta = {
            "subreddits": subreddits,
            "backfilled": True,
            "dedicated": True,
            "window_posts": window_posts,
        }
        meta_with_posts = json.dumps({**base_meta, "top_posts": top_posts})
        meta_plain = json.dumps(base_meta)

        for metric_name, metric_value, meta in [
            ("dedicated_posts_per_day", posts_per_day, meta_with_posts),
            ("dedicated_comments_per_post", comments_per_post, meta_plain),
            ("dedicated_score_per_post", score_per_post, meta_plain),
        ]:
            execute_write(
                UPSERT_SQL,
                (
                    topic_id,
                    "reddit",
                    metric_name,
                    metric_value,
                    meta,
                    current,
                ),
            )

        rows_stored += 3
        current += timedelta(days=1)

    logger.info("Stored %d signal_snapshot rows for topic_id=%d", rows_stored, topic_id)
    return rows_stored, min_date, max_date


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Backfill dedicated subreddit post history"
    )
    parser.add_argument("--topic-id", type=int, help="Single topic ID to backfill")
    parser.add_argument(
        "--all", action="store_true", help="Backfill all 5 backtest topics"
    )
    args = parser.parse_args()

    if not args.topic_id and not args.all:
        parser.error("Provide --topic-id or --all")

    if args.all:
        targets = TOPIC_SUBS
    else:
        if args.topic_id not in TOPIC_SUBS:
            parser.error(
                f"Topic {args.topic_id} not in TOPIC_SUBS mapping. Known: {list(TOPIC_SUBS.keys())}"
            )
        targets = {args.topic_id: TOPIC_SUBS[args.topic_id]}

    total_rows = 0
    for tid, subs in targets.items():
        print(f"\n--- Topic {tid}: {subs} ---")
        rows, min_d, max_d = backfill_dedicated(tid, subs)
        total_rows += rows
        if min_d and max_d:
            print(f"  Stored {rows} rows ({min_d} to {max_d})")
        else:
            print("  No data found")

    print(f"\nDone. Total rows stored: {total_rows}")
