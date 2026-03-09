import logging
import time
from datetime import date, timedelta
from urllib.parse import quote

import requests

from sources.base import BaseSource, DiscoveryResult, MetricResult
from sources.config import already_measured_today, get_source_config
from sources.retry import retry_on_transient

logger = logging.getLogger(__name__)

WIKI_API = (
    "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article"
    "/en.wikipedia/all-access/all-agents/{article}/daily/{start}/{end}"
)
TOP_API = (
    "https://wikimedia.org/api/rest_v1/metrics/pageviews/top"
    "/en.wikipedia/all-access/{year}/{month:02d}/{day:02d}"
)
HEADERS = {"User-Agent": "audience-intelligence/1.0 (research project)"}


def encode_title(title):
    return quote(title.replace(" ", "_"), safe="()_")


@retry_on_transient()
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


@retry_on_transient()
def fetch_top_pages(target_date):
    url = TOP_API.format(
        year=target_date.year, month=target_date.month, day=target_date.day
    )
    resp = requests.get(url, headers=HEADERS, timeout=30)
    if resp.status_code == 404:
        return []
    resp.raise_for_status()
    articles = resp.json().get("items", [])
    if articles:
        return articles[0].get("articles", [])
    return []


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

        # Fetch all articles in a single 7-day range call each (covers yesterday)
        week_ago = yesterday - timedelta(days=6)
        total_views = 0
        articles_found = []

        for article in articles:
            try:
                items = fetch_pageviews(article, week_ago, yesterday)
            except requests.HTTPError as e:
                logger.warning("HTTP error for '%s': %s", article, e)
                continue
            if not items:
                continue
            articles_found.append(article)
            # Only count yesterday's views from the range response
            for item in items:
                item_date = item.get("timestamp", "")[:8]
                if item_date == yesterday.strftime("%Y%m%d"):
                    total_views += item.get("views", 0)
            time.sleep(0.5)

        if not articles_found:
            logger.info("No Wikipedia data for topic=%s", topic_slug)
            return []

        results = [
            MetricResult(
                source="wikipedia",
                topic_id=topic_id,
                metric_name="page_views",
                metric_value=float(total_views),
                metadata={"articles": articles_found, "source_api": "wikimedia"},
                snapshot_date=yesterday,
            )
        ]

        # Check if any tracked article appeared in yesterday's top 1000
        top_hit = 0.0
        hit_article = None
        try:
            top_pages = fetch_top_pages(yesterday)
            top_titles = {p.get("article", "").lower() for p in top_pages}
            for article in articles_found:
                encoded = article.replace(" ", "_")
                if encoded.lower() in top_titles:
                    top_hit = 1.0
                    hit_article = article
                    logger.info(
                        "Wikipedia top-1000 hit: '%s' for topic=%s",
                        article,
                        topic_slug,
                    )
                    break
        except Exception as e:
            logger.debug("Could not check top pages: %s", e)

        results.append(
            MetricResult(
                source="wikipedia",
                topic_id=topic_id,
                metric_name="top_1000_flag",
                metric_value=top_hit,
                metadata={
                    "article": hit_article,
                    "source_api": "wikimedia_top",
                },
                snapshot_date=yesterday,
            )
        )

        return results

    def health_check(self) -> dict:
        try:
            probe_date = date.today() - timedelta(days=2)
            items = fetch_pageviews(
                "Python_(programming_language)", probe_date, probe_date
            )
            return {"source": "wikipedia", "healthy": bool(items)}
        except Exception as e:
            return {"source": "wikipedia", "healthy": False, "error": str(e)}
