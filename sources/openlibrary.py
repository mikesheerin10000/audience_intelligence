import logging
from datetime import date

import requests

from sources.base import BaseSource, DiscoveryResult, MetricResult
from sources.config import already_measured_today, get_source_config

logger = logging.getLogger(__name__)

SEARCH_URL = "https://openlibrary.org/search.json"
BOOKSHELVES_URL = "https://openlibrary.org{work_key}/bookshelves.json"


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
        return docs[0]
    except Exception as e:
        logger.warning("Open Library search error for '%s': %s", title, e)
        return None


def fetch_bookshelves(work_key):
    if not work_key:
        return None
    url = BOOKSHELVES_URL.format(work_key=work_key)
    try:
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
        return resp.json().get("counts", {})
    except Exception as e:
        logger.debug("Open Library bookshelves error for '%s': %s", work_key, e)
        return None


class OpenLibrarySource(BaseSource):
    def discover(self) -> list[DiscoveryResult]:
        return []

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        if already_measured_today(topic_id, "openlibrary"):
            logger.debug(
                "Open Library: already measured today for topic=%s, skipping",
                topic_slug,
            )
            return []

        cfg = get_source_config(topic_id, "openlibrary")
        if not cfg:
            return []

        title = cfg.get("title", topic_slug)
        author = cfg.get("author", "")
        work_key = cfg.get("work_key")

        book = search_book(title, author)
        if not book:
            logger.info("No Open Library results for topic=%s", topic_slug)
            return []

        today = date.today()
        resolved_work_key = work_key or book.get("key", "")
        meta = {
            "work_key": resolved_work_key,
            "title": book.get("title", ""),
            "source_api": "openlibrary_search",
        }

        metric_fields = {
            "want_to_read_count": book.get("want_to_read_count"),
            "currently_reading_count": book.get("currently_reading_count"),
            "ratings_count": book.get("ratings_count"),
            "edition_count": book.get("edition_count"),
        }

        # Try bookshelves endpoint for more accurate counts
        shelves = fetch_bookshelves(resolved_work_key)
        if shelves:
            meta["source_api"] = "openlibrary_bookshelves"
            if shelves.get("want_to_read") is not None:
                metric_fields["want_to_read_count"] = shelves["want_to_read"]
            if shelves.get("currently_reading") is not None:
                metric_fields["currently_reading_count"] = shelves["currently_reading"]
            if shelves.get("already_read") is not None:
                metric_fields["already_read_count"] = shelves["already_read"]

        results = []
        for metric_name, value in metric_fields.items():
            if value is not None:
                results.append(
                    MetricResult(
                        source="openlibrary",
                        topic_id=topic_id,
                        metric_name=metric_name,
                        metric_value=float(value),
                        metadata=meta,
                        snapshot_date=today,
                    )
                )

        if results:
            logger.info("Open Library: topic=%s metrics=%d", topic_slug, len(results))
        return results

    def health_check(self) -> dict:
        try:
            book = search_book("Pride and Prejudice", "Jane Austen")
            return {"source": "openlibrary", "healthy": book is not None}
        except Exception as e:
            return {"source": "openlibrary", "healthy": False, "error": str(e)}
