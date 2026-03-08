import logging
import time
from datetime import date, datetime, timedelta, timezone

import requests

from sources.base import BaseSource, DiscoveryResult, MetricResult
from sources.config import already_measured_today, get_source_config

logger = logging.getLogger(__name__)

API_BASE = "https://arctic-shift.photon-reddit.com/api"
HEADERS = {"User-Agent": "audience-intelligence/1.0 (research project)"}
REQUEST_DELAY = 0.5
REQUEST_TIMEOUT = 30


class ArcticShiftSource(BaseSource):
    def discover(self) -> list[DiscoveryResult]:
        return []

    def _get(self, path, params=None):
        try:
            time.sleep(REQUEST_DELAY)
            url = f"{API_BASE}{path}"
            resp = requests.get(
                url, params=params, headers=HEADERS, timeout=REQUEST_TIMEOUT
            )
            if resp.status_code == 200:
                return resp.json()
            logger.warning("Arctic Shift returned %d for %s", resp.status_code, path)
            return None
        except requests.RequestException as e:
            logger.warning("Arctic Shift request failed: %s", e)
            return None

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        yesterday = date.today() - timedelta(days=1)

        if already_measured_today(topic_id, "arctic_shift", yesterday):
            logger.debug(
                "Arctic Shift: already measured yesterday for topic=%s, skipping",
                topic_slug,
            )
            return []

        cfg = get_source_config(topic_id, "arctic_shift")
        if not cfg:
            cfg = get_source_config(topic_id, "reddit")
        if not cfg:
            logger.info("No arctic_shift or reddit config for topic=%s", topic_slug)
            return []

        subreddits = cfg.get("subreddits", [])
        search_terms = cfg.get("search_terms", [])

        day_start = int(
            datetime(
                yesterday.year, yesterday.month, yesterday.day, tzinfo=timezone.utc
            ).timestamp()
        )
        day_end = day_start + 86400

        total_posts = 0
        total_score = 0
        total_comments = 0

        for sub in subreddits:
            data = self._get(
                "/posts/search",
                params={
                    "subreddit": sub,
                    "after": day_start,
                    "before": day_end,
                    "limit": 100,
                },
            )
            if not data:
                continue
            posts = data.get("data", [])
            total_posts += len(posts)
            for p in posts:
                total_score += p.get("score", 0)
                total_comments += p.get("num_comments", 0)

        mention_posts = 0
        for term in search_terms:
            for sub in subreddits:
                data = self._get(
                    "/posts/search",
                    params={
                        "subreddit": sub,
                        "q": term,
                        "after": day_start,
                        "before": day_end,
                        "limit": 100,
                    },
                )
                if not data:
                    continue
                posts = data.get("data", [])
                mention_posts += len(posts)

        if total_posts == 0 and mention_posts == 0:
            logger.info(
                "No Arctic Shift data for topic=%s on %s", topic_slug, yesterday
            )
            return []

        comments_per_post_avg = (
            round(total_comments / total_posts, 2) if total_posts > 0 else 0.0
        )

        base_metadata = {
            "topic_slug": topic_slug,
            "subreddits": subreddits,
            "search_terms": search_terms,
            "source_api": "arctic_shift",
        }

        results = []

        if total_posts > 0:
            results.append(
                MetricResult(
                    source="arctic_shift",
                    topic_id=topic_id,
                    metric_name="posts_per_day",
                    metric_value=float(total_posts),
                    metadata={**base_metadata, "total_score": total_score},
                    snapshot_date=yesterday,
                )
            )
            results.append(
                MetricResult(
                    source="arctic_shift",
                    topic_id=topic_id,
                    metric_name="comments_per_post_avg",
                    metric_value=comments_per_post_avg,
                    metadata={**base_metadata, "total_comments": total_comments},
                    snapshot_date=yesterday,
                )
            )

        if mention_posts > 0:
            results.append(
                MetricResult(
                    source="arctic_shift",
                    topic_id=topic_id,
                    metric_name="mention_posts_per_day",
                    metric_value=float(mention_posts),
                    metadata={**base_metadata},
                    snapshot_date=yesterday,
                )
            )

        logger.info(
            "Arctic Shift measurement complete for topic=%s: %d dedicated posts, %d mention posts",
            topic_slug,
            total_posts,
            mention_posts,
        )
        return results

    def health_check(self) -> dict:
        try:
            data = self._get(
                "/posts/search",
                params={
                    "subreddit": "AskReddit",
                    "limit": 1,
                },
            )
            return {
                "source": "arctic_shift",
                "healthy": data is not None and "data" in data,
            }
        except Exception as e:
            return {"source": "arctic_shift", "healthy": False, "error": str(e)}
