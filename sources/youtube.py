import json
import logging
import random
import time
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from config import settings
from config.categories import GENRE_SEARCH_QUERIES
from db.connection import execute_batch
from sources.base import BaseSource, DiscoveryResult, MetricResult
from sources.config import already_measured_today

logger = logging.getLogger(__name__)

SEARCH_LIST_COST = 100
VIDEO_LIST_COST = 1
DAILY_QUOTA_LIMIT = settings.YOUTUBE_DAILY_QUOTA
QUERIES_PER_DAY = 40
MAX_RESULTS_PER_SEARCH = 50
BATCH_SIZE = 50
MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 2.0


class QuotaTracker:
    def __init__(self, daily_limit: int = DAILY_QUOTA_LIMIT):
        self._daily_limit = daily_limit
        self._used = 0
        self._reset_date = date.today()

    @property
    def remaining(self) -> int:
        self._maybe_reset()
        return max(0, self._daily_limit - self._used)

    @property
    def used(self) -> int:
        self._maybe_reset()
        return self._used

    def _maybe_reset(self):
        today = date.today()
        if today > self._reset_date:
            self._used = 0
            self._reset_date = today

    def consume(self, units: int) -> bool:
        self._maybe_reset()
        if self._used + units > self._daily_limit:
            logger.warning(
                "Quota would be exceeded: used=%d, requested=%d, limit=%d",
                self._used,
                units,
                self._daily_limit,
            )
            return False
        self._used += units
        return True

    def can_afford(self, units: int) -> bool:
        self._maybe_reset()
        return (self._used + units) <= self._daily_limit


class YouTubeSource(BaseSource):
    def __init__(self):
        self._api_key = settings.YOUTUBE_API_KEY
        self._service = None
        self._quota = QuotaTracker()
        self._last_successful_call: Optional[datetime] = None
        self._errors: list[dict] = []
        self._rotation_seed_date = date.today()

    def _get_service(self):
        if self._service is None:
            self._service = build("youtube", "v3", developerKey=self._api_key)
        return self._service

    def _select_daily_queries(self) -> list[str]:
        seed = int(self._rotation_seed_date.toordinal())
        rng = random.Random(seed)
        queries = list(GENRE_SEARCH_QUERIES)
        rng.shuffle(queries)
        return queries[:QUERIES_PER_DAY]

    def _retry_api_call(self, callable_fn, quota_cost: int):
        for attempt in range(MAX_RETRIES):
            if not self._quota.can_afford(quota_cost):
                logger.warning("Insufficient quota for API call (cost=%d)", quota_cost)
                return None

            try:
                result = callable_fn()
                self._quota.consume(quota_cost)
                self._last_successful_call = datetime.now(timezone.utc)
                return result
            except HttpError as e:
                status = e.resp.status if e.resp else 0
                error_entry = {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "status": status,
                    "message": str(e),
                    "attempt": attempt + 1,
                }
                self._errors.append(error_entry)
                logger.error(
                    "YouTube API error (attempt %d/%d, status=%d): %s",
                    attempt + 1,
                    MAX_RETRIES,
                    status,
                    e,
                )

                if status == 403 and "quotaExceeded" in str(e):
                    self._quota.consume(self._quota.remaining)
                    logger.error("Quota exhausted per API response")
                    return None

                if status in (403, 429, 500, 503):
                    sleep_time = RETRY_BACKOFF_BASE**attempt + random.uniform(0, 1)
                    logger.info("Sleeping %.1fs before retry", sleep_time)
                    time.sleep(sleep_time)
                    continue

                return None
            except Exception as e:
                self._errors.append(
                    {
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "status": 0,
                        "message": str(e),
                        "attempt": attempt + 1,
                    }
                )
                logger.exception("Unexpected error during YouTube API call")
                return None

        logger.error("All %d retries exhausted", MAX_RETRIES)
        return None

    def _search_videos(self, query: str, published_after: str) -> list[dict]:
        service = self._get_service()

        def _call():
            return (
                service.search()
                .list(
                    part="snippet",
                    q=query,
                    type="video",
                    order="date",
                    publishedAfter=published_after,
                    maxResults=MAX_RESULTS_PER_SEARCH,
                    regionCode="US",
                    relevanceLanguage="en",
                )
                .execute()
            )

        response = self._retry_api_call(_call, SEARCH_LIST_COST)
        if response is None:
            return []

        items = response.get("items", [])
        return [item for item in items if item.get("id", {}).get("videoId")]

    def _get_video_details(self, video_ids: list[str]) -> list[dict]:
        if not video_ids:
            return []

        all_details = []
        service = self._get_service()

        for i in range(0, len(video_ids), BATCH_SIZE):
            batch_ids = video_ids[i : i + BATCH_SIZE]
            cost = len(batch_ids) * VIDEO_LIST_COST

            def _call(ids=batch_ids):
                return (
                    service.videos()
                    .list(
                        id=",".join(ids),
                        part="statistics,snippet",
                    )
                    .execute()
                )

            response = self._retry_api_call(_call, cost)
            if response is None:
                continue

            all_details.extend(response.get("items", []))

        return all_details

    def _compute_confidence(self, video: dict) -> float:
        stats = video.get("statistics", {})
        view_count = int(stats.get("viewCount", 0))
        comment_count = int(stats.get("commentCount", 0))
        like_count = int(stats.get("likeCount", 0))

        score = 0.0
        if view_count > 100_000:
            score += 0.3
        elif view_count > 10_000:
            score += 0.2
        elif view_count > 1_000:
            score += 0.1

        if comment_count > 1_000:
            score += 0.2
        elif comment_count > 100:
            score += 0.1

        if like_count > 5_000:
            score += 0.2
        elif like_count > 500:
            score += 0.1

        engagement_rate = 0.0
        if view_count > 0:
            engagement_rate = (like_count + comment_count) / view_count
        if engagement_rate > 0.05:
            score += 0.2
        elif engagement_rate > 0.02:
            score += 0.1

        return min(1.0, max(0.0, round(score, 3)))

    def _determine_growth_indicator(self, video: dict) -> Optional[str]:
        stats = video.get("statistics", {})
        view_count = int(stats.get("viewCount", 0))
        comment_count = int(stats.get("commentCount", 0))

        snippet = video.get("snippet", {})
        published_str = snippet.get("publishedAt", "")
        if not published_str:
            return None

        try:
            published_dt = datetime.fromisoformat(published_str.replace("Z", "+00:00"))
            age_hours = (
                datetime.now(timezone.utc) - published_dt
            ).total_seconds() / 3600
        except (ValueError, TypeError):
            return None

        if age_hours <= 0:
            return None

        views_per_hour = view_count / age_hours
        if views_per_hour > 10_000:
            return "viral"
        if views_per_hour > 1_000:
            return "rapid_growth"
        if views_per_hour > 100:
            return "growing"
        if comment_count > 500 and age_hours < 48:
            return "high_engagement"
        return None

    def _store_discovery_results(self, results: list[DiscoveryResult]):
        if not results:
            return

        query = """
            INSERT INTO youtube_discovery
                (source, raw_title, confidence, growth_indicator, category_context, metadata, discovered_at)
            VALUES
                (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT DO NOTHING
        """
        now = datetime.now(timezone.utc)
        params_list = [
            (
                r.source,
                r.raw_title,
                r.confidence,
                r.growth_indicator,
                r.category_context,
                json.dumps(r.metadata),
                now,
            )
            for r in results
        ]

        try:
            execute_batch(query, params_list)
            logger.info(
                "Stored %d discovery results in youtube_discovery", len(params_list)
            )
        except Exception:
            logger.exception("Failed to store discovery results")

    def discover(self) -> list[DiscoveryResult]:
        logger.info("Starting YouTube discovery cycle")
        queries = self._select_daily_queries()
        seven_days_ago = (datetime.now(timezone.utc) - timedelta(days=7)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

        all_results: list[DiscoveryResult] = []
        seen_video_ids: set[str] = set()

        for query in queries:
            if not self._quota.can_afford(SEARCH_LIST_COST):
                logger.warning(
                    "Stopping discovery: insufficient quota (remaining=%d)",
                    self._quota.remaining,
                )
                break

            search_items = self._search_videos(query, seven_days_ago)
            if not search_items:
                continue

            video_ids = []
            for item in search_items:
                vid = item["id"]["videoId"]
                if vid not in seen_video_ids:
                    video_ids.append(vid)
                    seen_video_ids.add(vid)

            if not video_ids:
                continue

            details = self._get_video_details(video_ids)

            for video in details:
                snippet = video.get("snippet", {})
                stats = video.get("statistics", {})
                title = snippet.get("title", "")
                video_id = video.get("id", "")

                confidence = self._compute_confidence(video)
                growth = self._determine_growth_indicator(video)

                result = DiscoveryResult(
                    source="youtube",
                    raw_title=title,
                    confidence=confidence,
                    growth_indicator=growth,
                    category_context=query,
                    metadata={
                        "video_id": video_id,
                        "channel_id": snippet.get("channelId", ""),
                        "channel_title": snippet.get("channelTitle", ""),
                        "published_at": snippet.get("publishedAt", ""),
                        "view_count": int(stats.get("viewCount", 0)),
                        "like_count": int(stats.get("likeCount", 0)),
                        "comment_count": int(stats.get("commentCount", 0)),
                        "category_id": snippet.get("categoryId", ""),
                        "tags": snippet.get("tags", []),
                        "description_snippet": (snippet.get("description", ""))[:500],
                    },
                )
                all_results.append(result)

        logger.info(
            "Discovery complete: %d results from %d queries (quota used=%d, remaining=%d)",
            len(all_results),
            len(queries),
            self._quota.used,
            self._quota.remaining,
        )

        self._store_discovery_results(all_results)
        return all_results

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        if already_measured_today(topic_id, "youtube"):
            logger.debug(
                "YouTube: already measured today for topic=%s, skipping", topic_slug
            )
            return []
        logger.info(
            "Measuring YouTube metrics for topic=%s (id=%d)", topic_slug, topic_id
        )
        today = date.today()
        seven_days_ago = (datetime.now(timezone.utc) - timedelta(days=7)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

        search_terms = [topic_slug] + aliases
        all_video_ids: list[str] = []
        seen_ids: set[str] = set()
        channel_ids: set[str] = set()

        for term in search_terms:
            if not self._quota.can_afford(SEARCH_LIST_COST):
                logger.warning(
                    "Stopping measurement searches: quota low (remaining=%d)",
                    self._quota.remaining,
                )
                break

            items = self._search_videos(term, seven_days_ago)
            for item in items:
                vid = item["id"]["videoId"]
                if vid not in seen_ids:
                    all_video_ids.append(vid)
                    seen_ids.add(vid)

        if not all_video_ids:
            logger.info("No videos found for topic=%s", topic_slug)
            return []

        details = self._get_video_details(all_video_ids)

        total_views = 0
        total_comments = 0
        top_video_views = 0
        top_video_id = ""

        for video in details:
            stats = video.get("statistics", {})
            snippet = video.get("snippet", {})
            views = int(stats.get("viewCount", 0))
            comments = int(stats.get("commentCount", 0))

            total_views += views
            total_comments += comments
            channel_ids.add(snippet.get("channelId", ""))

            if views > top_video_views:
                top_video_views = views
                top_video_id = video.get("id", "")

        video_count = len(details)
        avg_views = total_views / video_count if video_count > 0 else 0.0
        creator_count = len(channel_ids - {""})

        base_metadata = {
            "topic_slug": topic_slug,
            "search_terms": search_terms,
            "video_ids_sampled": len(all_video_ids),
            "quota_used_total": self._quota.used,
        }

        metrics = [
            MetricResult(
                source="youtube",
                topic_id=topic_id,
                metric_name="video_count_7d",
                metric_value=float(video_count),
                metadata={**base_metadata},
                snapshot_date=today,
            ),
            MetricResult(
                source="youtube",
                topic_id=topic_id,
                metric_name="total_views_7d",
                metric_value=float(total_views),
                metadata={**base_metadata},
                snapshot_date=today,
            ),
            MetricResult(
                source="youtube",
                topic_id=topic_id,
                metric_name="avg_views_per_video",
                metric_value=round(avg_views, 2),
                metadata={**base_metadata},
                snapshot_date=today,
            ),
            MetricResult(
                source="youtube",
                topic_id=topic_id,
                metric_name="creator_count",
                metric_value=float(creator_count),
                metadata={**base_metadata},
                snapshot_date=today,
            ),
            MetricResult(
                source="youtube",
                topic_id=topic_id,
                metric_name="comment_volume_7d",
                metric_value=float(total_comments),
                metadata={**base_metadata},
                snapshot_date=today,
            ),
            MetricResult(
                source="youtube",
                topic_id=topic_id,
                metric_name="top_video_views",
                metric_value=float(top_video_views),
                metadata={**base_metadata, "top_video_id": top_video_id},
                snapshot_date=today,
            ),
        ]

        logger.info(
            "Measurement complete for topic=%s: %d videos, %d views, %d creators",
            topic_slug,
            video_count,
            total_views,
            creator_count,
        )
        return metrics

    def health_check(self) -> dict:
        status = {
            "source": "youtube",
            "healthy": True,
            "quota_daily_limit": DAILY_QUOTA_LIMIT,
            "quota_used": self._quota.used,
            "quota_remaining": self._quota.remaining,
            "last_successful_call": (
                self._last_successful_call.isoformat()
                if self._last_successful_call
                else None
            ),
            "recent_errors": self._errors[-10:] if self._errors else [],
            "error_count": len(self._errors),
        }

        if not self._api_key:
            status["healthy"] = False
            status["reason"] = "YOUTUBE_API_KEY not configured"
            return status

        if self._quota.remaining < SEARCH_LIST_COST:
            status["healthy"] = False
            status["reason"] = "Daily quota exhausted"
            return status

        try:
            service = self._get_service()
            response = self._retry_api_call(
                lambda: (
                    service.videos()
                    .list(
                        id="dQw4w9WgXcQ",
                        part="snippet",
                    )
                    .execute()
                ),
                VIDEO_LIST_COST,
            )
            if response is None:
                status["healthy"] = False
                status["reason"] = "API probe call failed"
        except Exception as e:
            status["healthy"] = False
            status["reason"] = f"Health check exception: {e}"

        return status
