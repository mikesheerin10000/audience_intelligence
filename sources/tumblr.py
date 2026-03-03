import logging
import time
from datetime import date, datetime, timedelta, timezone

import requests

from config.settings import TUMBLR_API_KEY
from sources.base import BaseSource, DiscoveryResult, MetricResult
from sources.config import already_measured_today, get_source_config

logger = logging.getLogger(__name__)

TAGGED_URL = "https://api.tumblr.com/v2/tagged"
DELAY = 3.6
MAX_RETRIES = 3


def fetch_tagged(tag, before=None):
    params = {
        "tag": tag,
        "api_key": TUMBLR_API_KEY,
        "limit": 20,
    }
    if before:
        params["before"] = int(before)

    for attempt in range(MAX_RETRIES):
        try:
            resp = requests.get(TAGGED_URL, params=params, timeout=30)
            if resp.status_code == 429:
                wait = 60 * (attempt + 1)
                logger.warning("Tumblr rate limited, sleeping %ds...", wait)
                time.sleep(wait)
                continue
            resp.raise_for_status()
            return resp.json().get("response", [])
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
            wait = 15 * (attempt + 1)
            logger.warning(
                "Tumblr request error (attempt %d): %s", attempt + 1, type(e).__name__
            )
            time.sleep(wait)

    return []


class TumblrSource(BaseSource):
    def discover(self) -> list[DiscoveryResult]:
        return []

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        if not TUMBLR_API_KEY:
            logger.debug("TUMBLR_API_KEY not set, skipping Tumblr")
            return []

        yesterday = date.today() - timedelta(days=1)

        if already_measured_today(topic_id, "tumblr", yesterday):
            logger.debug(
                "Tumblr: already measured yesterday for topic=%s, skipping", topic_slug
            )
            return []

        cfg = get_source_config(topic_id, "tumblr")
        if not cfg:
            return []

        tags = cfg.get("tags", [])
        if not tags:
            return []
        cutoff_ts = datetime(
            yesterday.year, yesterday.month, yesterday.day, tzinfo=timezone.utc
        ).timestamp()
        end_ts = cutoff_ts + 86400

        total_posts = 0
        total_notes = 0

        for tag in tags:
            posts = fetch_tagged(tag, before=int(end_ts))
            for post in posts:
                ts = post.get("timestamp", 0)
                if cutoff_ts <= ts < end_ts:
                    total_posts += 1
                    total_notes += post.get("note_count", 0)
            time.sleep(DELAY)

        if total_posts == 0:
            logger.info("No Tumblr posts yesterday for topic=%s", topic_slug)
            return []

        meta = {"tags": tags, "source_api": "tumblr_v2_tagged"}
        return [
            MetricResult(
                source="tumblr",
                topic_id=topic_id,
                metric_name="posts_per_day",
                metric_value=float(total_posts),
                metadata=meta,
                snapshot_date=yesterday,
            ),
            MetricResult(
                source="tumblr",
                topic_id=topic_id,
                metric_name="notes_per_day",
                metric_value=float(total_notes),
                metadata=meta,
                snapshot_date=yesterday,
            ),
        ]

    def health_check(self) -> dict:
        if not TUMBLR_API_KEY:
            return {
                "source": "tumblr",
                "healthy": False,
                "reason": "TUMBLR_API_KEY not set",
            }
        try:
            posts = fetch_tagged("books")
            return {"source": "tumblr", "healthy": bool(posts)}
        except Exception as e:
            return {"source": "tumblr", "healthy": False, "error": str(e)}
