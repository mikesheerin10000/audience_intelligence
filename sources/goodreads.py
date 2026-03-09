import json
import logging
import re
import time
from datetime import date

import requests

from sources.base import BaseSource, DiscoveryResult, MetricResult
from sources.config import already_measured_today, get_source_config
from sources.retry import retry_on_transient

logger = logging.getLogger(__name__)

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
BOOK_URL = "https://www.goodreads.com/book/show/{book_id}"


def make_session(book_id):
    session = requests.Session()
    session.headers.update({"User-Agent": UA})
    book_url = BOOK_URL.format(book_id=book_id)
    session.get(book_url, timeout=30)
    time.sleep(1)
    return session


@retry_on_transient()
def fetch_book_stats(session, book_id):
    url = BOOK_URL.format(book_id=book_id)
    resp = session.get(url, timeout=30)
    resp.raise_for_status()

    stats = {}
    ld_match = re.search(
        r'<script type="application/ld\+json">(.*?)</script>', resp.text, re.DOTALL
    )
    if ld_match:
        try:
            ld = json.loads(ld_match.group(1))
            ar = ld.get("aggregateRating", {})
            stats["total_ratings"] = ar.get("ratingCount", 0)
            stats["total_reviews"] = ar.get("reviewCount", 0)
            stats["avg_rating"] = ar.get("ratingValue", 0)
        except (json.JSONDecodeError, KeyError):
            pass

    next_match = re.search(
        r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', resp.text, re.DOTALL
    )
    if next_match:
        try:
            data = json.loads(next_match.group(1))
            apollo = data.get("props", {}).get("pageProps", {}).get("apolloState", {})
            for key, val in apollo.items():
                if key.startswith("Work:") and isinstance(val, dict) and "stats" in val:
                    ws = val["stats"]
                    stats["total_ratings"] = ws.get(
                        "ratingsCount", stats.get("total_ratings", 0)
                    )
                    stats["total_reviews"] = ws.get(
                        "textReviewsCount", stats.get("total_reviews", 0)
                    )
                    stats["avg_rating"] = ws.get(
                        "averageRating", stats.get("avg_rating", 0)
                    )
                    break
        except (json.JSONDecodeError, KeyError):
            pass

    return stats


class GoodreadsSource(BaseSource):
    def discover(self) -> list[DiscoveryResult]:
        return []

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        if already_measured_today(topic_id, "goodreads"):
            logger.debug(
                "Goodreads: already measured today for topic=%s, skipping", topic_slug
            )
            return []

        cfg = get_source_config(topic_id, "goodreads")
        if not cfg:
            return []

        book_id = cfg.get("book_id")
        if not book_id:
            return []

        today = date.today()
        try:
            session = make_session(book_id)
            stats = fetch_book_stats(session, book_id)
        except Exception as e:
            logger.warning(
                "Goodreads fetch failed for topic=%s book=%s: %s",
                topic_slug,
                book_id,
                e,
            )
            return []

        if not stats:
            return []

        meta = {"book_id": book_id, "title": cfg.get("title", topic_slug)}
        results = []
        for metric_name in ("total_ratings", "total_reviews", "avg_rating"):
            value = stats.get(metric_name)
            if value is not None:
                results.append(
                    MetricResult(
                        source="goodreads",
                        topic_id=topic_id,
                        metric_name=metric_name,
                        metric_value=float(value),
                        metadata=meta,
                        snapshot_date=today,
                    )
                )

        logger.info(
            "Goodreads: topic=%s ratings=%s reviews=%s avg=%.2f",
            topic_slug,
            stats.get("total_ratings", "?"),
            stats.get("total_reviews", "?"),
            float(stats.get("avg_rating", 0)),
        )
        return results

    def health_check(self) -> dict:
        try:
            resp = requests.get(
                "https://www.goodreads.com", timeout=15, headers={"User-Agent": UA}
            )
            return {"source": "goodreads", "healthy": resp.status_code == 200}
        except Exception as e:
            return {"source": "goodreads", "healthy": False, "error": str(e)}
