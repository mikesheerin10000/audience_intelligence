import calendar
import json
import logging
import time
from datetime import date

import requests

from config.settings import YOUTUBE_API_KEY
from db.connection import execute_write
from scripts.common import UPSERT_SQL, run_backfill_main

logger = logging.getLogger(__name__)

SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"

TOPIC_QUERIES = {
    636: {
        "q": "heated rivalry rachel reid",
        "label": "Heated Rivalry",
        "start_year": 2019,
    },
    637: {
        "q": "fourth wing rebecca yarros",
        "label": "Fourth Wing",
        "start_year": 2023,
    },
    638: {
        "q": "acotar court of thorns and roses",
        "label": "ACOTAR",
        "start_year": 2015,
    },
    639: {"q": "the last of us", "label": "The Last of Us", "start_year": 2013},
    640: {"q": "daisy jones and the six", "label": "Daisy Jones", "start_year": 2018},
    641: {"q": "queens gambit chess", "label": "Queen's Gambit", "start_year": 2016},
    642: {"q": "the witcher", "label": "The Witcher", "start_year": 2013},
    643: {
        "q": "salt fat acid heat samin nosrat",
        "label": "Salt Fat Acid Heat",
        "start_year": 2017,
    },
    644: {
        "q": "the home edit organizing",
        "label": "The Home Edit",
        "start_year": 2019,
    },
    645: {"q": "virgin river robyn carr", "label": "Virgin River", "start_year": 2019},
    646: {
        "q": "it ends with us colleen hoover",
        "label": "It Ends With Us",
        "start_year": 2016,
    },
    647: {"q": "bridgerton julia quinn", "label": "Bridgerton", "start_year": 2020},
}


def fetch_month_count(query, year, month):
    _, last_day = calendar.monthrange(year, month)
    published_after = f"{year:04d}-{month:02d}-01T00:00:00Z"
    published_before = f"{year:04d}-{month:02d}-{last_day:02d}T23:59:59Z"

    params = {
        "part": "id",
        "q": query,
        "type": "video",
        "publishedAfter": published_after,
        "publishedBefore": published_before,
        "maxResults": 0,
        "key": YOUTUBE_API_KEY,
    }

    resp = requests.get(SEARCH_URL, params=params, timeout=30)
    if resp.status_code == 403:
        data = resp.json()
        reason = data.get("error", {}).get("errors", [{}])[0].get("reason", "")
        if reason in ("quotaExceeded", "rateLimitExceeded"):
            logger.error("YouTube API quota exceeded")
            return None
        if reason == "accessNotConfigured":
            logger.error(
                "YouTube Data API v3 not enabled. Visit Google Cloud Console to enable it."
            )
            return None
        resp.raise_for_status()
    resp.raise_for_status()

    data = resp.json()
    return data.get("pageInfo", {}).get("totalResults", 0)


def backfill_topic(topic_id, cfg, _args=None):
    today = date.today()
    query = cfg["q"]
    months_stored = 0

    year = cfg["start_year"]
    month = 1
    while date(year, month, 1) <= today:
        count = fetch_month_count(query, year, month)
        if count is None:
            logger.error("Quota exceeded, stopping at %d-%02d", year, month)
            break

        _, last_day = calendar.monthrange(year, month)
        snapshot_date = date(year, month, last_day)

        meta = json.dumps(
            {
                "query": query,
                "source_api": "youtube_data_v3",
                "backfilled": True,
            }
        )

        execute_write(
            UPSERT_SQL,
            (
                topic_id,
                "youtube",
                "video_count",
                float(count),
                meta,
                snapshot_date,
            ),
        )
        months_stored += 1
        logger.info("  %d-%02d: %d videos", year, month, count)

        time.sleep(0.2)
        month += 1
        if month > 12:
            month = 1
            year += 1

    logger.info(
        "Stored %d months of YouTube data for topic %d (%s)",
        months_stored,
        topic_id,
        cfg["label"],
    )
    return months_stored


def _pre_check(_args):
    if not YOUTUBE_API_KEY:
        print("YOUTUBE_API_KEY not set in environment")
        raise SystemExit(1)


if __name__ == "__main__":
    run_backfill_main(
        TOPIC_QUERIES,
        backfill_topic,
        "Backfill YouTube video counts per month via Data API v3",
        pre_check=_pre_check,
    )
