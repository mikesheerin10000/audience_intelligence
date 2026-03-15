import json
import logging
import time
from datetime import date, datetime, timezone

import requests

from config.settings import SERPAPI_KEY
from db.connection import execute_write
from scripts.common import UPSERT_SQL, run_backfill_main

logger = logging.getLogger(__name__)

SERPAPI_URL = "https://serpapi.com/search"

TOPIC_KEYWORDS = {
    636: {
        "q": "heated rivalry book",
        "date": "2020-01-01 2026-02-15",
        "label": "Heated Rivalry",
    },
    637: {"q": "fourth wing", "date": "2022-01-01 2026-02-15", "label": "Fourth Wing"},
    638: {"q": "acotar", "date": "2016-01-01 2026-02-15", "label": "ACOTAR"},
    639: {
        "q": "the last of us",
        "date": "2013-01-01 2026-02-15",
        "label": "The Last of Us",
    },
    640: {
        "q": "daisy jones and the six",
        "date": "2018-01-01 2026-02-15",
        "label": "Daisy Jones",
    },
    641: {
        "q": "queens gambit",
        "date": "2016-01-01 2026-02-15",
        "label": "Queen's Gambit",
    },
    642: {"q": "the witcher", "date": "2013-01-01 2026-02-15", "label": "The Witcher"},
    643: {
        "q": "salt fat acid heat",
        "date": "2016-01-01 2026-02-15",
        "label": "Salt Fat Acid Heat",
    },
    644: {
        "q": "the home edit",
        "date": "2018-01-01 2026-02-15",
        "label": "The Home Edit",
    },
    645: {
        "q": "virgin river",
        "date": "2018-01-01 2026-02-15",
        "label": "Virgin River",
    },
    646: {
        "q": "it ends with us colleen hoover",
        "date": "2016-01-01 2026-02-15",
        "label": "It Ends With Us",
    },
    647: {"q": "bridgerton", "date": "2019-01-01 2026-02-15", "label": "Bridgerton"},
}


def fetch_interest_over_time(query: str, date_range: str) -> dict:
    params = {
        "engine": "google_trends",
        "q": query,
        "date": date_range,
        "geo": "US",
        "data_type": "TIMESERIES",
        "api_key": SERPAPI_KEY,
    }
    resp = requests.get(SERPAPI_URL, params=params, timeout=30)
    resp.raise_for_status()
    return resp.json()


def fetch_related_queries(query: str, date_range: str) -> dict:
    params = {
        "engine": "google_trends",
        "q": query,
        "date": date_range,
        "geo": "US",
        "data_type": "RELATED_QUERIES",
        "api_key": SERPAPI_KEY,
    }
    resp = requests.get(SERPAPI_URL, params=params, timeout=30)
    resp.raise_for_status()
    return resp.json()


def store_timeseries(topic_id: int, data: dict, keyword: str):
    timeline = data.get("interest_over_time", {}).get("timeline_data", [])
    if not timeline:
        logger.warning("No timeline data for topic_id=%d", topic_id)
        return 0

    count = 0
    for point in timeline:
        ts = int(point.get("timestamp", 0))
        if ts == 0:
            continue
        snapshot_date = datetime.fromtimestamp(ts, tz=timezone.utc).date()

        values = point.get("values", [])
        if not values:
            continue
        interest = values[0].get("extracted_value", 0)

        meta = json.dumps(
            {
                "keyword": keyword,
                "source_api": "serpapi",
                "backfilled": True,
            }
        )

        execute_write(
            UPSERT_SQL,
            (
                topic_id,
                "google_trends",
                "interest_over_time",
                float(interest),
                meta,
                snapshot_date,
            ),
        )
        count += 1

    logger.info("Stored %d interest_over_time points for topic_id=%d", count, topic_id)
    return count


def store_related(topic_id: int, data: dict, keyword: str):
    rising = data.get("related_queries", {}).get("rising", [])
    if not rising:
        return

    queries = [r.get("query", "") for r in rising[:20]]
    meta = json.dumps(
        {
            "keyword": keyword,
            "source_api": "serpapi",
            "rising_queries": queries,
        }
    )
    today = date.today()
    execute_write(
        UPSERT_SQL,
        (
            topic_id,
            "google_trends",
            "related_rising_queries",
            float(len(queries)),
            meta,
            today,
        ),
    )
    logger.info(
        "Stored %d rising related queries for topic_id=%d", len(queries), topic_id
    )


def backfill_topic(topic_id, cfg, args=None):
    fetch_related_flag = getattr(args, "related", False) if args else False
    credits_used = 0

    data = fetch_interest_over_time(cfg["q"], cfg["date"])
    credits_used += 1
    count = store_timeseries(topic_id, data, cfg["q"])
    print(f"  Stored {count} weekly data points (1 credit)")

    if fetch_related_flag:
        time.sleep(1)
        rel_data = fetch_related_queries(cfg["q"], cfg["date"])
        credits_used += 1
        store_related(topic_id, rel_data, cfg["q"])
        rising = rel_data.get("related_queries", {}).get("rising", [])
        top_queries = [r.get("query", "") for r in rising[:5]]
        print(f"  Related rising: {top_queries} (1 credit)")

    time.sleep(1)
    return count


def _pre_check(_args):
    if not SERPAPI_KEY:
        print("SERPAPI_KEY not set in environment")
        raise SystemExit(1)


def _extra_args(parser):
    parser.add_argument(
        "--related",
        action="store_true",
        help="Also fetch related queries (+1 credit each)",
    )


if __name__ == "__main__":
    run_backfill_main(
        TOPIC_KEYWORDS,
        backfill_topic,
        "Backfill Google Trends via SerpAPI",
        pre_check=_pre_check,
        extra_args=_extra_args,
    )
