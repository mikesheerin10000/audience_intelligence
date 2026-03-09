import argparse
import heapq
import json
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from db.connection import execute_query, execute_write
from engine.cross_platform import compute_composite_score, save_scores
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


def backfill_mentions(topic_id: int, keywords: list[str], subreddits: list[str]):
    reddit = RedditSource()
    all_posts = {}

    for sub in subreddits:
        for kw in keywords:
            logger.info("Searching r/%s for '%s'...", sub, kw)
            posts = reddit.search_subreddit_posts(sub, kw)
            for p in posts:
                post_id = p.get("id") or p.get("name")
                if post_id not in all_posts:
                    all_posts[post_id] = p

    logger.info("Total unique posts: %d", len(all_posts))

    daily = defaultdict(
        lambda: {
            "post_count": 0,
            "comment_sum": 0,
            "score_sum": 0,
            "subs": set(),
            "posts": [],
        }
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
        day["subs"].add(p.get("subreddit", ""))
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
        window_subs = set()
        for d in range(7):
            check_date = window_start + timedelta(days=d)
            if check_date in daily:
                window_posts += daily[check_date]["post_count"]
                window_comments += daily[check_date]["comment_sum"]
                window_subs.update(daily[check_date]["subs"])

        posts_per_day = round(window_posts / 7.0, 4)
        comments_per_post = (
            round(window_comments / window_posts, 4) if window_posts > 0 else 0.0
        )
        community_count = len(window_subs)

        window_all_posts = []
        for d in range(7):
            check_date = window_start + timedelta(days=d)
            if check_date in daily:
                window_all_posts.extend(daily[check_date]["posts"])
        top_posts = _get_top_posts(window_all_posts)

        base_meta = {
            "subreddits": sorted(window_subs),
            "keywords": keywords,
            "backfilled": True,
            "window_posts": window_posts,
        }
        meta_with_posts = json.dumps({**base_meta, "top_posts": top_posts})
        meta_plain = json.dumps(base_meta)

        for metric_name, metric_value, meta in [
            ("posts_per_day_avg", posts_per_day, meta_with_posts),
            ("comments_per_post_avg", comments_per_post, meta_plain),
            ("community_count", float(community_count), meta_plain),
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


def rescore_topic(topic_id: int, start_date: date, end_date: date):
    current = start_date
    scored = 0
    while current <= end_date:
        try:
            score = compute_composite_score(topic_id, current)
            save_scores([score], current)
            scored += 1
        except Exception:
            logger.exception("Failed to score topic_id=%d on %s", topic_id, current)
        current += timedelta(days=1)
    logger.info("Re-scored %d days for topic_id=%d", scored, topic_id)
    return scored


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Backfill Reddit broader community mentions for a topic"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--topic-id", type=int, help="Topic ID to backfill")
    group.add_argument(
        "--topic-name", type=str, help="Topic name (case-insensitive lookup)"
    )
    parser.add_argument(
        "--keywords",
        nargs="+",
        required=True,
        help="Search keywords (e.g. 'heated rivalry' 'rachel reid')",
    )
    parser.add_argument(
        "--subreddits",
        nargs="+",
        required=True,
        help="Broader subreddits to search (e.g. RomanceBooks Fantasy)",
    )
    parser.add_argument(
        "--rescore", action="store_true", help="Re-score all dates after backfill"
    )
    args = parser.parse_args()

    if args.topic_id:
        topic_id = args.topic_id
    else:
        rows = execute_query(
            "SELECT id, display_name FROM topic WHERE LOWER(display_name) = LOWER(%s)",
            (args.topic_name,),
        )
        if not rows:
            parser.error(f"No topic found matching '{args.topic_name}'")
        topic_id = rows[0]["id"]
        print(f"Resolved '{args.topic_name}' -> topic_id={topic_id}")

    rows, min_d, max_d = backfill_mentions(topic_id, args.keywords, args.subreddits)

    if rows > 0 and args.rescore and min_d and max_d:
        rescore_topic(topic_id, min_d, max_d)

    print(f"Done. Stored {rows} signal_snapshot rows.")
