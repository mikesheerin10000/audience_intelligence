import logging
import re
from datetime import date, datetime
from time import mktime
from typing import Optional

import feedparser
import requests

from db.connection import execute_write
from sources.base import BaseSource, DiscoveryResult, MetricResult

logger = logging.getLogger(__name__)

TRADE_RSS_FEEDS = [
    "https://variety.com/feed/",
    "https://deadline.com/feed/",
    "https://www.hollywoodreporter.com/feed/",
]

ADAPTATION_KEYWORDS = [
    "optioned",
    "greenlit",
    "adaptation",
    "based on",
    "premiere",
    "viewership",
    "ratings",
    "ordered to series",
    "development",
    "book-to-screen",
    "renewed",
    "cancelled",
]

FEED_SOURCE_NAMES = {
    "variety.com": "Variety",
    "deadline.com": "Deadline",
    "hollywoodreporter.com": "The Hollywood Reporter",
}

REQUEST_TIMEOUT = 30
USER_AGENT = "AudienceIntelligence/1.0 (trade-press-scanner)"


class TradePressSource(BaseSource):
    def __init__(self):
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": USER_AGENT})
        self._keyword_pattern = re.compile(
            "|".join(re.escape(kw) for kw in ADAPTATION_KEYWORDS),
            re.IGNORECASE,
        )
        self._feed_errors: list[dict] = []

    def _fetch_feed(self, feed_url: str) -> Optional[feedparser.FeedParserDict]:
        try:
            response = self._session.get(feed_url, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            parsed = feedparser.parse(response.content)
            if parsed.bozo and parsed.bozo_exception:
                logger.warning(
                    "Feed parse warning for %s: %s", feed_url, parsed.bozo_exception
                )
            return parsed
        except requests.RequestException as exc:
            logger.error("Failed to fetch feed %s: %s", feed_url, exc)
            self._feed_errors.append(
                {
                    "feed_url": feed_url,
                    "error": str(exc),
                    "timestamp": datetime.utcnow().isoformat(),
                }
            )
            return None
        except Exception as exc:
            logger.error(
                "Unexpected error fetching feed %s: %s", feed_url, exc, exc_info=True
            )
            self._feed_errors.append(
                {
                    "feed_url": feed_url,
                    "error": str(exc),
                    "timestamp": datetime.utcnow().isoformat(),
                }
            )
            return None

    def _extract_source_name(self, feed_url: str) -> str:
        for domain, name in FEED_SOURCE_NAMES.items():
            if domain in feed_url:
                return name
        return feed_url

    def _matches_keywords(self, text: str) -> list[str]:
        matches = self._keyword_pattern.findall(text)
        return list(set(m.lower() for m in matches))

    def _parse_published_date(self, entry: dict) -> Optional[date]:
        published_parsed = entry.get("published_parsed")
        if published_parsed:
            try:
                return date.fromtimestamp(mktime(published_parsed))
            except (ValueError, OverflowError, OSError):
                pass

        published_str = entry.get("published", "")
        if published_str:
            for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d"):
                try:
                    return datetime.strptime(published_str, fmt).date()
                except ValueError:
                    continue

        return date.today()

    def _extract_summary(self, entry: dict) -> str:
        summary = entry.get("summary", "") or entry.get("description", "")
        clean = re.sub(r"<[^>]+>", "", summary)
        clean = re.sub(r"\s+", " ", clean).strip()
        return clean[:1000]

    def _persist_adaptation_signal(
        self,
        topic_id: Optional[int],
        signal_type: str,
        title: str,
        network_or_platform: Optional[str],
        source_url: str,
        source_name: str,
        published_date: date,
        summary: str,
    ):
        insert_sql = """
            INSERT INTO adaptation_signal
                (topic_id, signal_type, title, network_or_platform,
                 source_url, source_name, published_date, summary)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT DO NOTHING
        """
        try:
            execute_write(
                insert_sql,
                (
                    topic_id,
                    signal_type,
                    title[:500],
                    network_or_platform,
                    source_url,
                    source_name,
                    published_date,
                    summary[:1000],
                ),
            )
        except Exception as exc:
            logger.error(
                "Failed to persist adaptation_signal for '%s': %s", title[:80], exc
            )

    def _detect_network_or_platform(self, text: str) -> Optional[str]:
        platforms = [
            "Netflix",
            "Hulu",
            "Disney+",
            "Disney Plus",
            "Amazon Prime",
            "Prime Video",
            "HBO",
            "HBO Max",
            "Max",
            "Apple TV+",
            "Apple TV Plus",
            "Peacock",
            "Paramount+",
            "Paramount Plus",
            "FX",
            "ABC",
            "NBC",
            "CBS",
            "Fox",
            "AMC",
            "Showtime",
            "Starz",
            "Tubi",
            "Roku",
            "Crackle",
        ]
        text_lower = text.lower()
        for platform in platforms:
            if platform.lower() in text_lower:
                return platform
        return None

    def discover(self) -> list[DiscoveryResult]:
        results: list[DiscoveryResult] = []

        logger.info(
            "Starting trade press discovery across %d feeds", len(TRADE_RSS_FEEDS)
        )

        for feed_url in TRADE_RSS_FEEDS:
            source_name = self._extract_source_name(feed_url)
            logger.info("Fetching feed: %s (%s)", feed_url, source_name)

            parsed = self._fetch_feed(feed_url)
            if parsed is None:
                continue

            entries = parsed.get("entries", [])
            logger.info("Feed %s returned %d entries", source_name, len(entries))
            match_count = 0

            for entry in entries:
                title = entry.get("title", "")
                summary = self._extract_summary(entry)
                link = entry.get("link", "")
                searchable_text = f"{title} {summary}"

                matched_keywords = self._matches_keywords(searchable_text)
                if not matched_keywords:
                    continue

                match_count += 1
                published_date = self._parse_published_date(entry)
                network = self._detect_network_or_platform(searchable_text)
                primary_signal = matched_keywords[0]

                confidence = min(0.9, 0.4 + 0.1 * len(matched_keywords))

                dr = DiscoveryResult(
                    source="trade_press",
                    raw_title=title,
                    confidence=confidence,
                    growth_indicator=primary_signal,
                    category_context=source_name,
                    metadata={
                        "source_url": link,
                        "source_name": source_name,
                        "published_date": published_date.isoformat(),
                        "summary": summary[:500],
                        "matched_keywords": matched_keywords,
                        "network_or_platform": network,
                    },
                )
                results.append(dr)

                self._persist_adaptation_signal(
                    topic_id=None,
                    signal_type=primary_signal,
                    title=title,
                    network_or_platform=network,
                    source_url=link,
                    source_name=source_name,
                    published_date=published_date,
                    summary=summary,
                )

            logger.info(
                "Feed %s: %d matching articles out of %d entries",
                source_name,
                match_count,
                len(entries),
            )

        logger.info(
            "Trade press discovery complete: %d total matching articles", len(results)
        )
        return results

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        logger.info(
            "measure() not applicable for trade_press source (topic_id=%d, slug='%s')",
            topic_id,
            topic_slug,
        )
        return []

    def health_check(self) -> dict:
        status = {
            "source": "trade_press",
            "healthy": False,
            "feeds_checked": 0,
            "feeds_ok": 0,
            "feeds_failed": 0,
            "checked_at": date.today().isoformat(),
            "recent_errors": self._feed_errors[-10:] if self._feed_errors else [],
        }

        for feed_url in TRADE_RSS_FEEDS:
            status["feeds_checked"] += 1
            try:
                response = self._session.get(feed_url, timeout=REQUEST_TIMEOUT)
                response.raise_for_status()
                parsed = feedparser.parse(response.content)
                entry_count = len(parsed.get("entries", []))
                if entry_count > 0:
                    status["feeds_ok"] += 1
                    logger.info(
                        "Health check OK for %s: %d entries", feed_url, entry_count
                    )
                else:
                    status["feeds_failed"] += 1
                    logger.warning("Health check: %s returned 0 entries", feed_url)
            except Exception as exc:
                status["feeds_failed"] += 1
                logger.error("Health check failed for %s: %s", feed_url, exc)

        status["healthy"] = status["feeds_ok"] > 0
        return status
