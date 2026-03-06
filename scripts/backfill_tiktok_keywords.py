import json
import logging
import time

from db.connection import execute_write
from scripts.common import UPSERT_SQL, run_backfill_main
from sources.tiktok import aggregate_posts_by_date, fetch_keyword_posts

logger = logging.getLogger(__name__)

TOPIC_QUERIES = {}


def backfill_topic(topic_id, cfg, args=None):
    keywords = cfg.get("keywords", [])
    if not keywords:
        logger.warning("No keywords for topic %d", topic_id)
        return 0

    all_posts = []
    for keyword in keywords:
        logger.info("Searching TikTok for '%s'...", keyword)
        try:
            posts = fetch_keyword_posts(keyword, period="30")
            logger.info("  '%s': %d posts", keyword, len(posts))
            all_posts.extend(posts)
        except Exception as e:
            logger.error("  Failed for '%s': %s", keyword, e)
        time.sleep(1)

    if not all_posts:
        logger.warning(
            "No TikTok data for topic %d (%s)", topic_id, cfg.get("label", "")
        )
        return 0

    daily = aggregate_posts_by_date(all_posts)
    meta = json.dumps(
        {"keywords": keywords, "source_api": "ensembledata_keyword_search"}
    )

    rows = 0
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
        rows += 1

    logger.info(
        "Stored %d days of TikTok data for topic %d (%s)",
        rows,
        topic_id,
        cfg.get("label", ""),
    )
    return rows


if __name__ == "__main__":
    run_backfill_main(
        TOPIC_QUERIES,
        backfill_topic,
        "Backfill TikTok keyword search activity via EnsembleData API",
    )
