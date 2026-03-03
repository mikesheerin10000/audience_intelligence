import json
import logging
import time
from datetime import date

import requests

from db.connection import execute_write
from scripts.common import UPSERT_SQL, run_backfill_main

logger = logging.getLogger(__name__)

SEARCH_URL = "https://openlibrary.org/search.json"
DELAY = 1.0

TOPIC_BOOKS = {
    636: {
        "label": "Heated Rivalry",
        "title": "Heated Rivalry",
        "author": "Rachel Reid",
    },
    637: {
        "label": "Fourth Wing",
        "title": "Fourth Wing",
        "author": "Rebecca Yarros",
    },
    638: {
        "label": "ACOTAR",
        "title": "A Court of Thorns and Roses",
        "author": "Sarah J. Maas",
    },
    640: {
        "label": "Daisy Jones",
        "title": "Daisy Jones & The Six",
        "author": "Taylor Jenkins Reid",
    },
    641: {
        "label": "Queen's Gambit",
        "title": "The Queen's Gambit",
        "author": "Walter Tevis",
    },
    642: {
        "label": "The Witcher",
        "title": "The Last Wish",
        "author": "Andrzej Sapkowski",
    },
    643: {
        "label": "Salt Fat Acid Heat",
        "title": "Salt, Fat, Acid, Heat",
        "author": "Samin Nosrat",
    },
    644: {
        "label": "The Home Edit",
        "title": "The Home Edit",
        "author": "Clea Shearer",
    },
    645: {
        "label": "Virgin River",
        "title": "Virgin River",
        "author": "Robyn Carr",
    },
    646: {
        "label": "It Ends With Us",
        "title": "It Ends with Us",
        "author": "Colleen Hoover",
    },
    647: {
        "label": "Bridgerton",
        "title": "The Duke and I",
        "author": "Julia Quinn",
    },
}


def search_book(title, author=""):
    params = {
        "q": title,
        "fields": (
            "key,title,edition_count,want_to_read_count,"
            "already_read_count,currently_reading_count,"
            "ratings_count,ratings_average,first_publish_year"
        ),
        "limit": 5,
    }
    if author:
        params["author"] = author

    try:
        resp = requests.get(SEARCH_URL, params=params, timeout=30)
        resp.raise_for_status()
        docs = resp.json().get("docs", [])
        if not docs:
            return None
        best = docs[0]
        logger.info(
            "  Found: %s (%s) -- key=%s",
            best.get("title"),
            best.get("first_publish_year"),
            best.get("key"),
        )
        return best
    except Exception as e:
        logger.warning("  Search error for '%s': %s", title, e)
        return None


def backfill_topic(topic_id, cfg, args=None):
    title = cfg.get("title", "")
    author = cfg.get("author", "")
    if not title:
        logger.warning("No title for topic %d", topic_id)
        return 0

    logger.info("Searching Open Library for '%s' by %s...", title, author)
    book = search_book(title, author)
    if not book:
        logger.warning(
            "No Open Library results for topic %d (%s)", topic_id, cfg.get("label", "")
        )
        return 0

    today = date.today()
    meta = json.dumps(
        {
            "work_key": book.get("key", ""),
            "title": book.get("title", ""),
            "source_api": "openlibrary_search",
        }
    )

    metrics = {
        "want_to_read_count": book.get("want_to_read_count"),
        "currently_reading_count": book.get("currently_reading_count"),
        "ratings_count": book.get("ratings_count"),
        "edition_count": book.get("edition_count"),
    }

    rows = 0
    for metric_name, value in metrics.items():
        if value is not None:
            execute_write(
                UPSERT_SQL,
                (
                    topic_id,
                    "openlibrary",
                    metric_name,
                    float(value),
                    meta,
                    today,
                ),
            )
            rows += 1
            logger.info("  %s = %s", metric_name, value)

    if rows:
        logger.info(
            "Stored %d metrics for topic %d (%s)", rows, topic_id, cfg.get("label", "")
        )
    else:
        logger.warning(
            "No metrics available for topic %d (%s)", topic_id, cfg.get("label", "")
        )

    time.sleep(DELAY)
    return rows


if __name__ == "__main__":
    run_backfill_main(
        TOPIC_BOOKS,
        backfill_topic,
        "Backfill Open Library reading stats (free, no auth)",
    )
