import logging
from datetime import date

import requests

from sources.base import BaseSource, DiscoveryResult, MetricResult
from sources.config import already_measured_today, get_source_config

logger = logging.getLogger(__name__)

API_URL = "https://www.googleapis.com/books/v1/volumes"


def fetch_volume(isbn=None, title=None, author=None):
    if isbn:
        params = {"q": f"isbn:{isbn}"}
    elif title:
        q = title
        if author:
            q += f"+inauthor:{author}"
        params = {"q": q, "maxResults": 1}
    else:
        return None

    try:
        resp = requests.get(API_URL, params=params, timeout=30)
        resp.raise_for_status()
        items = resp.json().get("items", [])
        if not items:
            return None
        return items[0]
    except Exception as e:
        logger.warning("Google Books API error: %s", e)
        return None


class GoogleBooksSource(BaseSource):
    def discover(self) -> list[DiscoveryResult]:
        return []

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        if already_measured_today(topic_id, "google_books"):
            logger.debug(
                "Google Books: already measured today for topic=%s, skipping",
                topic_slug,
            )
            return []

        cfg = get_source_config(topic_id, "google_books")
        if not cfg:
            return []

        isbn = cfg.get("isbn")
        title = cfg.get("title", topic_slug)
        author = cfg.get("author", "")

        volume = fetch_volume(isbn=isbn, title=title, author=author)
        if not volume:
            logger.info("No Google Books results for topic=%s", topic_slug)
            return []

        volume_info = volume.get("volumeInfo", {})
        today = date.today()
        meta = {
            "google_books_id": volume.get("id", ""),
            "title": volume_info.get("title", ""),
            "source_api": "google_books_v1",
        }

        metric_fields = {
            "average_rating": volume_info.get("averageRating"),
            "ratings_count": volume_info.get("ratingsCount"),
        }

        results = []
        for metric_name, value in metric_fields.items():
            if value is not None:
                results.append(
                    MetricResult(
                        source="google_books",
                        topic_id=topic_id,
                        metric_name=metric_name,
                        metric_value=float(value),
                        metadata=meta,
                        snapshot_date=today,
                    )
                )

        if results:
            logger.info(
                "Google Books: topic=%s metrics=%d", topic_slug, len(results)
            )
        return results

    def health_check(self) -> dict:
        try:
            volume = fetch_volume(isbn="9780141439518")
            return {"source": "google_books", "healthy": volume is not None}
        except Exception as e:
            return {"source": "google_books", "healthy": False, "error": str(e)}
