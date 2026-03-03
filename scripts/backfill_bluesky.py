import json
import logging
import time
from collections import defaultdict
from datetime import datetime

import requests

from db.connection import execute_write
from scripts.common import UPSERT_SQL, run_backfill_main

logger = logging.getLogger(__name__)

SEARCH_URL = "https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts"
DELAY = 1.0
MAX_PAGES = 20

TOPIC_QUERIES = {
    636: {
        "label": "Heated Rivalry",
        "keywords": ["heated rivalry", "rachel reid game changers"],
        "start_year": 2019,
    },
    637: {
        "label": "Fourth Wing",
        "keywords": ["fourth wing", "rebecca yarros empyrean"],
        "start_year": 2023,
    },
    638: {
        "label": "ACOTAR",
        "keywords": ["acotar", "a court of thorns and roses"],
        "start_year": 2015,
    },
    639: {
        "label": "The Last of Us",
        "keywords": ["the last of us", "tlou"],
        "start_year": 2013,
    },
    640: {
        "label": "Daisy Jones",
        "keywords": ["daisy jones and the six", "daisy jones"],
        "start_year": 2019,
    },
    641: {
        "label": "Queen's Gambit",
        "keywords": ["the queen's gambit", "queens gambit"],
        "start_year": 2020,
    },
    642: {
        "label": "The Witcher",
        "keywords": ["the witcher"],
        "start_year": 2015,
    },
    643: {
        "label": "Salt Fat Acid Heat",
        "keywords": ["salt fat acid heat"],
        "start_year": 2017,
    },
    645: {
        "label": "Virgin River",
        "keywords": ["virgin river"],
        "start_year": 2019,
    },
    646: {
        "label": "It Ends With Us",
        "keywords": ["it ends with us", "colleen hoover"],
        "start_year": 2016,
    },
    647: {
        "label": "Bridgerton",
        "keywords": ["bridgerton"],
        "start_year": 2020,
    },
}


def search_posts(query, since=None, until=None, cursor=None):
    params = {"q": query, "limit": 100}
    if since:
        params["since"] = since
    if until:
        params["until"] = until
    if cursor:
        params["cursor"] = cursor

    try:
        resp = requests.get(SEARCH_URL, params=params, timeout=30)
        if resp.status_code == 429:
            logger.warning("Rate limited, sleeping 60s...")
            time.sleep(60)
            resp = requests.get(SEARCH_URL, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        return data.get("posts", []), data.get("cursor")
    except Exception as e:
        logger.warning("Search error for '%s': %s", query, e)
        return [], None


def backfill_topic(topic_id, cfg, args=None):
    keywords = cfg.get("keywords", [])
    if not keywords:
        logger.warning("No keywords for topic %d", topic_id)
        return 0

    daily_posts = defaultdict(int)
    daily_engagement = defaultdict(float)

    for keyword in keywords:
        logger.info("Searching Bluesky for '%s'...", keyword)
        cursor = None
        pages = 0

        while pages < MAX_PAGES:
            posts, cursor = search_posts(keyword, cursor=cursor)
            if not posts:
                break

            for post in posts:
                created = post.get("record", {}).get("createdAt", "")
                if not created:
                    continue
                try:
                    dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
                    d = dt.date()
                except (ValueError, TypeError):
                    continue

                daily_posts[d] += 1
                likes = post.get("likeCount", 0) or 0
                reposts = post.get("repostCount", 0) or 0
                replies = post.get("replyCount", 0) or 0
                daily_engagement[d] += likes + reposts + replies

            pages += 1
            if not cursor:
                break
            time.sleep(DELAY)

        logger.info("  '%s': %d pages fetched", keyword, pages)

    if not daily_posts:
        logger.warning(
            "No Bluesky data for topic %d (%s)", topic_id, cfg.get("label", "")
        )
        return 0

    meta = json.dumps(
        {
            "keywords": keywords,
            "source_api": "bluesky_public_search",
        }
    )

    rows = 0
    for d in sorted(daily_posts):
        execute_write(
            UPSERT_SQL,
            (
                topic_id,
                "bluesky",
                "posts_per_day",
                float(daily_posts[d]),
                meta,
                d,
            ),
        )
        count = daily_posts[d]
        avg_eng = daily_engagement[d] / count if count > 0 else 0
        execute_write(
            UPSERT_SQL,
            (
                topic_id,
                "bluesky",
                "engagement_avg",
                round(avg_eng, 2),
                meta,
                d,
            ),
        )
        rows += 1

    logger.info(
        "Stored %d days of Bluesky data for topic %d (%s)",
        rows,
        topic_id,
        cfg.get("label", ""),
    )
    return rows


if __name__ == "__main__":
    run_backfill_main(
        TOPIC_QUERIES,
        backfill_topic,
        "Backfill Bluesky post activity via public search API",
    )
