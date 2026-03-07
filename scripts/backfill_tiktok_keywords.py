import argparse
import json
import logging
import time

from db.connection import execute_query, execute_write
from scripts.common import UPSERT_SQL
from sources.tiktok import (
    aggregate_posts_by_date,
    bucket_posts_by_date,
    fetch_keyword_posts,
    filter_relevant_posts,
    get_top_posts,
)

logger = logging.getLogger(__name__)


def _load_config_from_db(topic_id):
    rows = execute_query(
        "SELECT display_name, source_config FROM topic WHERE id = %s", [topic_id]
    )
    if not rows:
        return None
    topic = rows[0]
    sc = topic.get("source_config") or {}
    tiktok_cfg = sc.get("tiktok", {})
    tiktok_cfg.setdefault("label", topic["display_name"])
    if tiktok_cfg.get("keywords"):
        return tiktok_cfg
    return {"keywords": [topic["display_name"]], "label": topic["display_name"]}


def backfill_topic(topic_id, cfg):
    keywords = cfg.get("keywords", [])
    if not keywords:
        logger.warning("No keywords for topic %d", topic_id)
        return 0

    all_posts = []
    primary_posts = []
    seen_ids = set()
    for i, keyword in enumerate(keywords):
        logger.info("Searching TikTok for '%s'...", keyword)
        try:
            posts = fetch_keyword_posts(keyword, period="30")
            deduped = 0
            for p in posts:
                pid = p.get("id") or p.get("video_id") or ""
                if pid and pid in seen_ids:
                    continue
                if pid:
                    seen_ids.add(pid)
                all_posts.append(p)
                if i == 0:
                    primary_posts.append(p)
                deduped += 1
            logger.info("  '%s': %d posts (%d new)", keyword, len(posts), deduped)
        except Exception as e:
            logger.error("  Failed for '%s': %s", keyword, e)
        time.sleep(1)

    if not all_posts:
        logger.warning(
            "No TikTok data for topic %d (%s)", topic_id, cfg.get("label", "")
        )
        return 0

    title = cfg.get("label", keywords[0])
    primary_posts = filter_relevant_posts(primary_posts, title)

    daily = aggregate_posts_by_date(all_posts)
    primary_by_date = bucket_posts_by_date(primary_posts)
    meta = json.dumps(
        {"keywords": keywords, "source_api": "ensembledata_keyword_search"}
    )

    rows = 0
    keyword_label = title
    for dt, stats in sorted(daily.items()):
        execute_write(
            UPSERT_SQL,
            (topic_id, "tiktok", "posts_per_day", float(stats["post_count"]), meta, dt),
        )
        execute_write(
            UPSERT_SQL,
            (topic_id, "tiktok", "avg_views", round(stats["avg_views"], 2), meta, dt),
        )
        execute_write(
            UPSERT_SQL,
            (
                topic_id,
                "tiktok",
                "unique_creators",
                float(stats["unique_creators"]),
                meta,
                dt,
            ),
        )
        day_top = get_top_posts(primary_by_date.get(dt, []), n=3)
        top_posts_json = json.dumps(day_top)
        execute_write(
            """
            INSERT INTO tiktok_keyword_daily
                (topic_id, keyword, post_count, total_views, total_likes,
                 total_shares, total_comments, unique_creators, avg_views, avg_likes,
                 snapshot_date, top_posts)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
            ON CONFLICT (topic_id, keyword, snapshot_date) DO UPDATE SET
                post_count      = EXCLUDED.post_count,
                total_views     = EXCLUDED.total_views,
                total_likes     = EXCLUDED.total_likes,
                total_shares    = EXCLUDED.total_shares,
                total_comments  = EXCLUDED.total_comments,
                unique_creators = EXCLUDED.unique_creators,
                avg_views       = EXCLUDED.avg_views,
                avg_likes       = EXCLUDED.avg_likes,
                top_posts       = EXCLUDED.top_posts,
                captured_at     = NOW()
            """,
            (
                topic_id,
                keyword_label,
                stats["post_count"],
                stats["total_views"],
                stats["total_likes"],
                stats["total_shares"],
                stats["total_comments"],
                stats["unique_creators"],
                stats["avg_views"],
                stats["avg_likes"],
                dt,
                top_posts_json,
            ),
        )
        rows += 1

    logger.info(
        "Stored %d days of TikTok data for topic %d (%s)",
        rows,
        topic_id,
        cfg.get("label", ""),
    )
    return rows


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Backfill TikTok keyword search activity via EnsembleData API"
    )
    parser.add_argument("--topic-id", type=int, required=True, help="Topic ID")
    parser.add_argument(
        "--config-json", type=str, help="JSON config override (e.g. from source_config)"
    )
    args = parser.parse_args()

    if args.config_json:
        cfg = json.loads(args.config_json)
    else:
        cfg = _load_config_from_db(args.topic_id)
        if not cfg:
            print(f"Topic {args.topic_id} not found")
            raise SystemExit(1)

    label = cfg.get("label", f"Topic {args.topic_id}")
    print(f"\n--- {label} (topic {args.topic_id}) ---")
    count = backfill_topic(args.topic_id, cfg)
    print(f"  Stored {count} data points")


if __name__ == "__main__":
    main()
