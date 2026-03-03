import logging
import time
from datetime import date, timedelta
from urllib.parse import quote

import requests

from sources.base import BaseSource, DiscoveryResult, MetricResult
from sources.config import already_measured_today, get_source_config

logger = logging.getLogger(__name__)

WIKI_API = (
    "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article"
    "/en.wikipedia/all-access/all-agents/{article}/daily/{start}/{end}"
)
HEADERS = {"User-Agent": "audience-intelligence/1.0 (research project)"}


def encode_title(title):
    return quote(title.replace(" ", "_"), safe="()_")


def fetch_pageviews(article, start_date, end_date):
    start = start_date.strftime("%Y%m%d") + "00"
    end = end_date.strftime("%Y%m%d") + "00"
    encoded = encode_title(article)
    url = WIKI_API.format(article=encoded, start=start, end=end)
    resp = requests.get(url, headers=HEADERS, timeout=30)
    if resp.status_code == 404:
        logger.warning("Article not found: %s", article)
        return []
    resp.raise_for_status()
    return resp.json().get("items", [])


class WikipediaSource(BaseSource):
    def discover(self) -> list[DiscoveryResult]:
        return []

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        yesterday = date.today() - timedelta(days=1)

        if already_measured_today(topic_id, "wikipedia", yesterday):
            logger.debug(
                "Wikipedia: already measured yesterday for topic=%s, skipping",
                topic_slug,
            )
            return []

        cfg = get_source_config(topic_id, "wikipedia")
        if not cfg:
            return []

        articles = cfg.get("articles", [])
        if not articles:
            return []
        total_views = 0
        articles_found = []

        for article in articles:
            try:
                items = fetch_pageviews(article, yesterday, yesterday)
            except requests.HTTPError as e:
                logger.warning("HTTP error for '%s': %s", article, e)
                continue
            if not items:
                continue
            articles_found.append(article)
            for item in items:
                total_views += item.get("views", 0)
            time.sleep(0.5)

        if not articles_found:
            logger.info("No Wikipedia data for topic=%s", topic_slug)
            return []

        return [
            MetricResult(
                source="wikipedia",
                topic_id=topic_id,
                metric_name="page_views",
                metric_value=float(total_views),
                metadata={"articles": articles_found, "source_api": "wikimedia"},
                snapshot_date=yesterday,
            )
        ]

    def health_check(self) -> dict:
        try:
            probe_date = date.today() - timedelta(days=2)
            items = fetch_pageviews(
                "Python_(programming_language)", probe_date, probe_date
            )
            return {"source": "wikipedia", "healthy": bool(items)}
        except Exception as e:
            return {"source": "wikipedia", "healthy": False, "error": str(e)}
