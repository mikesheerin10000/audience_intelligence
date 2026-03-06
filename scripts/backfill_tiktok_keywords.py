import argparse
import json
import logging
import time

from db.connection import execute_query, execute_write
from scripts.common import UPSERT_SQL
from sources.tiktok import aggregate_posts_by_date, fetch_keyword_posts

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
    if tiktok_cfg.get("keywords"):
        return tiktok_cfg
    return {"keywords": [topic["display_name"]], "label": topic["display_name"]}


def backfill_topic(topic_id, cfg):
    keywords = cfg.get("keywords", [])
    if not keywords:
        logger.warning("No keywords for topic %d", topic_id)
        return 0

    all_posts = []
    seen_ids = set()
    for keyword in keywords:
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
