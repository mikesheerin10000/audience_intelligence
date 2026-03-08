import logging
import time
from datetime import date, timedelta

import requests

from sources.base import BaseSource, DiscoveryResult, MetricResult
from sources.config import already_measured_today, get_source_config

logger = logging.getLogger(__name__)

SEARCH_URL = "https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts"
GET_POSTS_URL = "https://public.api.bsky.app/xrpc/app.bsky.feed.getPosts"
DELAY = 1.0


def search_posts(query, since=None, until=None, cursor=None):
    params = {"q": query, "limit": 100}
    if since:
        params["since"] = since
    if until:
        params["until"] = until
    if cursor:
        params["cursor"] = cursor

    try:
        resp = requests.get(SEARCH_URL, params=params, timeout=30)
        if resp.status_code == 429:
            logger.warning("Bluesky rate limited, sleeping 60s...")
            time.sleep(60)
            resp = requests.get(SEARCH_URL, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        return data.get("posts", []), data.get("cursor")
    except Exception as e:
        logger.warning("Bluesky search error for '%s': %s", query, e)
        return [], None


def get_posts_engagement(uris):
    if not uris:
        return []
    results = []
    # getPosts accepts up to 25 URIs per call
    for i in range(0, len(uris), 25):
        batch = uris[i : i + 25]
        try:
            resp = requests.get(
                GET_POSTS_URL, params={"uris": batch}, timeout=30
            )
            if resp.status_code == 429:
                time.sleep(60)
                resp = requests.get(
                    GET_POSTS_URL, params={"uris": batch}, timeout=30
                )
            resp.raise_for_status()
            results.extend(resp.json().get("posts", []))
        except Exception as e:
            logger.warning("Bluesky getPosts error: %s", e)
        time.sleep(0.5)
    return results


class BlueskySource(BaseSource):
    def discover(self) -> list[DiscoveryResult]:
        return []

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        yesterday = date.today() - timedelta(days=1)

        if already_measured_today(topic_id, "bluesky", yesterday):
            logger.debug(
                "Bluesky: already measured yesterday for topic=%s, skipping", topic_slug
            )
            return []

        cfg = get_source_config(topic_id, "bluesky")
        if not cfg:
            return []

        keywords = cfg.get("keywords", [])
        if not keywords:
            keywords = [topic_slug] + aliases

        today = date.today()
        since_str = yesterday.isoformat() + "T00:00:00Z"
        until_str = today.isoformat() + "T00:00:00Z"

        all_uris = []
        total_posts = 0
        total_likes = 0
        total_reposts = 0
        total_replies = 0

        for keyword in keywords:
            posts, _ = search_posts(keyword, since=since_str, until=until_str)
            for post in posts:
                total_posts += 1
                total_likes += post.get("likeCount", 0) or 0
                total_reposts += post.get("repostCount", 0) or 0
                total_replies += post.get("replyCount", 0) or 0
                uri = post.get("uri")
                if uri:
                    all_uris.append(uri)
            time.sleep(DELAY)

        if total_posts == 0:
            logger.info("No Bluesky posts for topic=%s", topic_slug)
            return []

        # Refine engagement counts from detailed fetch (more accurate than search)
        # but preserve the original total_posts count from search
        if all_uris:
            detailed = get_posts_engagement(all_uris[:100])
            if detailed:
                sampled_likes = sum(p.get("likeCount", 0) or 0 for p in detailed)
                sampled_reposts = sum(p.get("repostCount", 0) or 0 for p in detailed)
                sampled_replies = sum(p.get("replyCount", 0) or 0 for p in detailed)
                # Scale engagement to full post count if we only sampled a subset
                scale = total_posts / len(detailed) if len(detailed) < total_posts else 1.0
                total_likes = int(sampled_likes * scale)
                total_reposts = int(sampled_reposts * scale)
                total_replies = int(sampled_replies * scale)

        total_engagement = total_likes + total_reposts + total_replies
        avg_engagement = total_engagement / total_posts if total_posts > 0 else 0

        meta = {"keywords": keywords, "source_api": "bluesky_public_search"}
        return [
            MetricResult(
                source="bluesky",
                topic_id=topic_id,
                metric_name="posts_per_day",
                metric_value=float(total_posts),
                metadata=meta,
                snapshot_date=yesterday,
            ),
            MetricResult(
                source="bluesky",
                topic_id=topic_id,
                metric_name="engagement_avg",
                metric_value=round(avg_engagement, 2),
                metadata=meta,
                snapshot_date=yesterday,
            ),
            MetricResult(
                source="bluesky",
                topic_id=topic_id,
                metric_name="total_likes",
                metric_value=float(total_likes),
                metadata=meta,
                snapshot_date=yesterday,
            ),
            MetricResult(
                source="bluesky",
                topic_id=topic_id,
                metric_name="total_reposts",
                metric_value=float(total_reposts),
                metadata=meta,
                snapshot_date=yesterday,
            ),
        ]

    def health_check(self) -> dict:
        try:
            search_posts("test")
            return {"source": "bluesky", "healthy": True}
        except Exception as e:
            return {"source": "bluesky", "healthy": False, "error": str(e)}
