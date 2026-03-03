import calendar
import logging
import re
import time
from datetime import date

import requests

from sources.base import BaseSource, DiscoveryResult, MetricResult
from sources.config import already_measured_today, get_source_config

logger = logging.getLogger(__name__)

AO3_SEARCH_URL = "https://archiveofourown.org/works/search"
HEADERS = {"User-Agent": "audience-intelligence/1.0 (research project)"}
DELAY = 5
MAX_RETRIES = 3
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
                "Could not parse count for tag='%s' month=%s", fandom_tag, date_from
            )
            return 0

        except requests.exceptions.Timeout:
            logger.warning("Timeout for tag='%s' (attempt %d)", fandom_tag, attempt + 1)
            time.sleep(10 * (attempt + 1))
        except requests.exceptions.RequestException as e:
            logger.warning("Request error for tag='%s': %s", fandom_tag, e)
            time.sleep(10 * (attempt + 1))

    return None


class AO3Source(BaseSource):
    def discover(self) -> list[DiscoveryResult]:
        return []

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        today = date.today()
        year, month = today.year, today.month
        _, last_day = calendar.monthrange(year, month)
        snapshot_date = date(year, month, last_day)

        if already_measured_today(topic_id, "ao3", snapshot_date):
            logger.debug(
                "AO3: already measured this month for topic=%s, skipping", topic_slug
            )
            return []

        cfg = get_source_config(topic_id, "ao3")
        if not cfg:
            return []

        tags = cfg.get("tags", [])
        if not tags:
            return []

        session = requests.Session()
        session.cookies.set("view_adult", "true", domain="archiveofourown.org")

        total_count = 0
        tags_queried = []

        for tag in tags:
            count = fetch_month_count(session, tag, year, month)
            if count is not None and count > 0:
                total_count += count
                tags_queried.append(tag)
            time.sleep(DELAY)

        if total_count == 0:
            logger.info("No AO3 works this month for topic=%s", topic_slug)
            return []

        return [
            MetricResult(
                source="ao3",
                topic_id=topic_id,
                metric_name="new_works",
                metric_value=float(total_count),
                metadata={"tags": tags_queried, "source_api": "ao3_search"},
                snapshot_date=snapshot_date,
            )
        ]

    def health_check(self) -> dict:
        try:
            session = requests.Session()
            resp = session.get(AO3_SEARCH_URL, params={"commit": "Search"}, timeout=30)
            return {"source": "ao3", "healthy": resp.status_code == 200}
        except Exception as e:
            return {"source": "ao3", "healthy": False, "error": str(e)}
