import calendar
import json
import logging
import re
import time
from collections import defaultdict
from datetime import date

import requests

from db.connection import execute_write
from scripts.common import UPSERT_SQL, run_backfill_main

logger = logging.getLogger(__name__)

AO3_SEARCH_URL = "https://archiveofourown.org/works/search"
HEADERS = {"User-Agent": "audience-intelligence/1.0 (research project)"}
DELAY = 5
MAX_RETRIES = 3

TOPIC_TAGS = {
    636: {
        "tags": ["Game Changers Series - Rachel Reid", "Heated Rivalry (TV)"],
        "label": "Heated Rivalry",
        "start_year": 2019,
    },
    637: {
        "tags": ["The Empyrean - Rebecca Yarros"],
        "label": "Fourth Wing",
        "start_year": 2023,
    },
    638: {
        "tags": ["A Court of Thorns and Roses Series - Sarah J. Maas"],
        "label": "ACOTAR",
        "start_year": 2015,
    },
    639: {
        "tags": ["The Last of Us (Video Games)", "The Last of Us (TV)"],
        "label": "The Last of Us",
        "start_year": 2013,
    },
    640: {
        "tags": [
            "Daisy Jones & The Six - Taylor Jenkins Reid",
            "Daisy Jones & The Six (TV)",
        ],
        "label": "Daisy Jones",
        "start_year": 2019,
    },
    641: {
        "tags": ["The Queen's Gambit (TV)", "The Queen's Gambit - Walter Tevis"],
        "label": "Queen's Gambit",
        "start_year": 2020,
    },
    642: {
        "tags": ["Wiedźmin | The Witcher - All Media Types"],
        "label": "The Witcher",
        "start_year": 2015,
    },
    645: {
        "tags": ["Virgin River (TV)"],
        "label": "Virgin River",
        "start_year": 2019,
    },
    646: {
        "tags": ["It Ends With Us - Colleen Hoover"],
        "label": "It Ends With Us",
        "start_year": 2016,
    },
    647: {
        "tags": ["Bridgerton (TV)", "Bridgerton Series - Julia Quinn"],
        "label": "Bridgerton",
        "start_year": 2020,
    },
}

COUNT_PATTERN = re.compile(r"([\d,]+)\s+Found")


def fetch_month_count(session, fandom_tag, year, month):
    _, last_day = calendar.monthrange(year, month)
    date_from = f"{year:04d}-{month:02d}-01"
    date_to = f"{year:04d}-{month:02d}-{last_day:02d}"

    params = {
        "work_search[fandom_names]": fandom_tag,
        "work_search[date_from]": date_from,
        "work_search[date_to]": date_to,
        "commit": "Search",
    }

    for attempt in range(MAX_RETRIES):
        try:
            resp = session.get(
                AO3_SEARCH_URL,
                params=params,
                headers=HEADERS,
                timeout=30,
                allow_redirects=True,
            )
            if resp.status_code == 429:
                wait = 60 * (attempt + 1)
                logger.warning("Rate limited by AO3, waiting %ds...", wait)
                time.sleep(wait)
                continue
            resp.raise_for_status()

            match = COUNT_PATTERN.search(resp.text)
            if match:
                return int(match.group(1).replace(",", ""))

            if "No results found" in resp.text or "0 Found" in resp.text:
                return 0

            logger.warning(
                "Could not parse count for tag='%s' month=%s (attempt %d)",
                fandom_tag,
                date_from,
                attempt + 1,
            )
            return 0

        except requests.exceptions.Timeout:
            logger.warning(
                "Timeout for tag='%s' month=%s (attempt %d)",
                fandom_tag,
                date_from,
                attempt + 1,
            )
            time.sleep(10 * (attempt + 1))
        except requests.exceptions.RequestException as e:
            logger.warning(
                "Request error for tag='%s' month=%s: %s", fandom_tag, date_from, e
            )
            time.sleep(10 * (attempt + 1))

    return None


def backfill_topic(topic_id, cfg, _args=None):
    today = date.today()
    monthly_totals = defaultdict(int)
    tag_names = []

    session = requests.Session()
    session.cookies.set("view_adult", "true", domain="archiveofourown.org")

    for tag in cfg["tags"]:
        logger.info("Fetching AO3 monthly counts for tag='%s'", tag)
        tag_names.append(tag)
        zero_streak = 0

        year = cfg["start_year"]
        month = 1
        while date(year, month, 1) <= today:
            count = fetch_month_count(session, tag, year, month)

            if count is None:
                logger.warning(
                    "Failed to fetch tag='%s' month=%d-%02d, skipping", tag, year, month
                )
            elif count > 0:
                _, last_day = calendar.monthrange(year, month)
                key = date(year, month, last_day)
                monthly_totals[key] += count
                zero_streak = 0
            else:
                zero_streak += 1

            time.sleep(DELAY)
            month += 1
            if month > 12:
                month = 1
                year += 1

    months_stored = 0
    total_works = 0
    meta_base = json.dumps({"tags": tag_names, "source_api": "ao3_search"})
    for snapshot_date in sorted(monthly_totals):
        count = monthly_totals[snapshot_date]
        execute_write(
            UPSERT_SQL,
            (
                topic_id,
                "ao3",
                "new_works",
                float(count),
                meta_base,
                snapshot_date,
            ),
        )
        months_stored += 1
        total_works += count

    logger.info(
        "Stored %d months (%d total works) for topic %d (%s)",
        months_stored,
        total_works,
        topic_id,
        cfg["label"],
    )
    return months_stored


if __name__ == "__main__":
    run_backfill_main(
        TOPIC_TAGS, backfill_topic, "Backfill AO3 fanfiction counts by month"
    )
