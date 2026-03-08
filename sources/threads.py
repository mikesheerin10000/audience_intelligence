import logging
import time
from datetime import date, datetime, timedelta, timezone

from ensembledata.api import EDClient
from ensembledata.api.errors import (
    STATUS_429_RATE_LIMIT_EXCEEDED,
    STATUS_495_UNITS_DEPLETED,
    EDError,
)

from config.settings import ENSEMBLEDATA_API_TOKEN
from sources.base import BaseSource, DiscoveryResult, MetricResult
from sources.config import already_measured_today, get_source_config

logger = logging.getLogger(__name__)

RATE_LIMIT_CODES = {STATUS_429_RATE_LIMIT_EXCEEDED, STATUS_495_UNITS_DEPLETED}
DELAY = 1.0

_shared_client = None


def _get_client():
    global _shared_client
    if _shared_client is None:
        _shared_client = EDClient(ENSEMBLEDATA_API_TOKEN)
    return _shared_client


def _extract_posts(data):
    posts = []
    for item in data:
        node = item.get("node", {})
        thread = node.get("thread", {})
        for ti in thread.get("thread_items", []):
            post = ti.get("post", {})
            if not post.get("pk"):
                continue
            user = post.get("user", {})
            caption = post.get("caption", {})
            text_info = post.get("text_post_app_info", {})
            posts.append(
                {
                    "pk": post["pk"],
                    "username": user.get("username", ""),
                    "taken_at": post.get("taken_at"),
                    "caption": caption.get("text", "")
                    if isinstance(caption, dict)
                    else str(caption or ""),
                    "like_count": post.get("like_count", 0) or 0,
                    "reply_count": text_info.get("direct_reply_count", 0) or 0,
                    "repost_count": text_info.get("repost_count", 0) or 0,
                    "quote_count": text_info.get("quote_count", 0) or 0,
                }
            )
    return posts


def search_keyword(keyword):
    client = _get_client()
    result = client.threads.search_keyword(name=keyword)
    return _extract_posts(result.data or [])


class ThreadsSource(BaseSource):
    def discover(self) -> list[DiscoveryResult]:
        return []

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        if not ENSEMBLEDATA_API_TOKEN:
            logger.debug("ENSEMBLEDATA_API_TOKEN not set, skipping Threads")
            return []

        yesterday = date.today() - timedelta(days=1)

        if already_measured_today(topic_id, "threads", yesterday):
            logger.debug(
                "Threads: already measured yesterday for topic=%s, skipping",
                topic_slug,
            )
            return []

        cfg = get_source_config(topic_id, "threads")
        if not cfg:
            return []

        keywords = cfg.get("keywords", [])
        if not keywords:
            keywords = [topic_slug] + aliases

        cutoff_start = datetime(
            yesterday.year, yesterday.month, yesterday.day, tzinfo=timezone.utc
        ).timestamp()
        cutoff_end = cutoff_start + 86400

        seen_pks = set()
        total_posts = 0
        total_likes = 0
        total_replies = 0
        total_reposts = 0
        creators = set()

        for keyword in keywords:
            try:
                posts = search_keyword(keyword)
            except EDError as e:
                if e.status_code in RATE_LIMIT_CODES:
                    logger.warning("Threads rate limited, stopping early")
                    break
                logger.error("Threads search failed for '%s': %s", keyword, e)
                continue
            except Exception as e:
                logger.error("Threads search failed for '%s': %s", keyword, e)
                continue

            for post in posts:
                pk = post["pk"]
                if pk in seen_pks:
                    continue

                taken_at = post.get("taken_at")
                if not taken_at or not (cutoff_start <= taken_at < cutoff_end):
                    continue

                seen_pks.add(pk)

                total_posts += 1
                total_likes += post["like_count"]
                total_replies += post["reply_count"]
                total_reposts += post["repost_count"] + post["quote_count"]
                if post["username"]:
                    creators.add(post["username"])

            time.sleep(DELAY)

        if total_posts == 0:
            logger.info("No Threads posts for topic=%s", topic_slug)
            return []

        meta = {"keywords": keywords, "source_api": "ensembledata_threads"}
        return [
            MetricResult(
                source="threads",
                topic_id=topic_id,
                metric_name="posts_per_day",
                metric_value=float(total_posts),
                metadata=meta,
                snapshot_date=yesterday,
            ),
            MetricResult(
                source="threads",
                topic_id=topic_id,
                metric_name="total_likes",
                metric_value=float(total_likes),
                metadata=meta,
                snapshot_date=yesterday,
            ),
            MetricResult(
                source="threads",
                topic_id=topic_id,
                metric_name="total_replies",
                metric_value=float(total_replies),
                metadata=meta,
                snapshot_date=yesterday,
            ),
            MetricResult(
                source="threads",
                topic_id=topic_id,
                metric_name="total_reposts",
                metric_value=float(total_reposts),
                metadata=meta,
                snapshot_date=yesterday,
            ),
            MetricResult(
                source="threads",
                topic_id=topic_id,
                metric_name="unique_creators",
                metric_value=float(len(creators)),
                metadata=meta,
                snapshot_date=yesterday,
            ),
        ]

    def health_check(self) -> dict:
        if not ENSEMBLEDATA_API_TOKEN:
            return {
                "source": "threads",
                "healthy": False,
                "reason": "ENSEMBLEDATA_API_TOKEN not set",
            }
        try:
            posts = search_keyword("books")
            return {"source": "threads", "healthy": bool(posts)}
        except Exception as e:
            return {"source": "threads", "healthy": False, "error": str(e)}
