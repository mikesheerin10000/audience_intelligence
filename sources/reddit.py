import logging
import time
import json
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import praw
from prawcore.exceptions import (
    ResponseException,
    RequestException,
    ServerError,
)

from sources.base import BaseSource, DiscoveryResult, MetricResult
from config.settings import REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, REDDIT_USER_AGENT
from config.categories import META_SUBREDDITS
from db.connection import execute_query, execute_write

logger = logging.getLogger(__name__)

RATE_LIMIT_REQUESTS = 100
RATE_LIMIT_WINDOW = 60
DISCOVERY_HOT_LIMIT = 25
DISCOVERY_RISING_LIMIT = 25
SEARCH_RESULT_LIMIT = 10
POSTS_SAMPLE_LIMIT = 100
MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 2.0


class RateLimiter:
    def __init__(self, max_requests: int = RATE_LIMIT_REQUESTS, window_seconds: int = RATE_LIMIT_WINDOW):
        self._max_requests = max_requests
        self._window_seconds = window_seconds
        self._timestamps: list[float] = []

    def wait_if_needed(self):
        now = time.monotonic()
        self._timestamps = [t for t in self._timestamps if now - t < self._window_seconds]
        if len(self._timestamps) >= self._max_requests:
            oldest = self._timestamps[0]
            sleep_time = self._window_seconds - (now - oldest) + 0.1
            if sleep_time > 0:
                logger.info("Rate limit reached, sleeping %.1fs", sleep_time)
                time.sleep(sleep_time)
        self._timestamps.append(time.monotonic())


class RedditSource(BaseSource):
    def __init__(self):
        self._reddit = praw.Reddit(
            client_id=REDDIT_CLIENT_ID,
            client_secret=REDDIT_CLIENT_SECRET,
            user_agent=REDDIT_USER_AGENT,
        )
        self._rate_limiter = RateLimiter()
        self._last_successful_call: Optional[datetime] = None
        self._errors: list[dict] = []
        self._request_count = 0

    def _api_call(self, callable_fn):
        for attempt in range(MAX_RETRIES):
            self._rate_limiter.wait_if_needed()
            try:
                result = callable_fn()
                self._last_successful_call = datetime.now(timezone.utc)
                self._request_count += 1
                return result
            except (ResponseException, ServerError) as e:
                error_entry = {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "message": str(e),
                    "attempt": attempt + 1,
                }
                self._errors.append(error_entry)
                logger.error(
                    "Reddit API error (attempt %d/%d): %s",
                    attempt + 1, MAX_RETRIES, e,
                )
                if attempt < MAX_RETRIES - 1:
                    sleep_time = RETRY_BACKOFF_BASE ** attempt + 0.5
                    logger.info("Sleeping %.1fs before retry", sleep_time)
                    time.sleep(sleep_time)
                continue
            except RequestException as e:
                self._errors.append({
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "message": str(e),
                    "attempt": attempt + 1,
                })
                logger.error("Reddit request error (attempt %d/%d): %s", attempt + 1, MAX_RETRIES, e)
                if attempt < MAX_RETRIES - 1:
                    sleep_time = RETRY_BACKOFF_BASE ** attempt + 0.5
                    time.sleep(sleep_time)
                continue
            except Exception as e:
                self._errors.append({
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "message": str(e),
                    "attempt": attempt + 1,
                })
                logger.exception("Unexpected error during Reddit API call")
                return None

        logger.error("All %d retries exhausted for Reddit API call", MAX_RETRIES)
        return None

    def _extract_subreddit_names_from_posts(self, posts) -> set[str]:
        names = set()
        for post in posts:
            title_lower = post.title.lower()
            if hasattr(post, "selftext"):
                body_lower = post.selftext.lower() if post.selftext else ""
            else:
                body_lower = ""
            text = title_lower + " " + body_lower
            if "r/" in text:
                import re
                mentions = re.findall(r'r/([a-zA-Z0-9_]+)', title_lower + " " + (post.selftext or ""))
                for mention in mentions:
                    if len(mention) >= 3:
                        names.add(mention)
        return names

    def _compute_confidence(self, subreddit) -> float:
        score = 0.0
        subscribers = subreddit.subscribers or 0
        active = subreddit.accounts_active or 0

        if subscribers > 100_000:
            score += 0.15
        elif subscribers > 10_000:
            score += 0.1
        elif subscribers > 1_000:
            score += 0.05

        if active > 5_000:
            score += 0.2
        elif active > 1_000:
            score += 0.15
        elif active > 100:
            score += 0.1

        if subscribers > 0:
            active_ratio = active / subscribers
            if active_ratio > 0.05:
                score += 0.3
            elif active_ratio > 0.02:
                score += 0.2
            elif active_ratio > 0.01:
                score += 0.1

        created_dt = datetime.fromtimestamp(subreddit.created_utc, tz=timezone.utc)
        age_days = (datetime.now(timezone.utc) - created_dt).days
        if age_days < 90:
            score += 0.2
        elif age_days < 365:
            score += 0.1

        return min(1.0, max(0.0, round(score, 3)))

    def _determine_growth_indicator(self, subreddit) -> Optional[str]:
        subscribers = subreddit.subscribers or 0
        active = subreddit.accounts_active or 0

        if subscribers == 0:
            return None

        active_ratio = active / subscribers
        created_dt = datetime.fromtimestamp(subreddit.created_utc, tz=timezone.utc)
        age_days = (datetime.now(timezone.utc) - created_dt).days

        if age_days < 30 and subscribers > 1_000:
            return "viral"
        if active_ratio > 0.05:
            return "rapid_growth"
        if active_ratio > 0.02:
            return "growing"
        if active > 500:
            return "high_engagement"
        return None

    def _store_community(self, subreddit) -> Optional[int]:
        created_dt = datetime.fromtimestamp(subreddit.created_utc, tz=timezone.utc)
        description = (subreddit.public_description or "")[:1000]

        rows = execute_write(
            """
            INSERT INTO reddit_community (subreddit, display_name, description, created_utc)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (subreddit) DO UPDATE SET
                display_name = EXCLUDED.display_name,
                description = EXCLUDED.description
            RETURNING id
            """,
            (
                subreddit.display_name,
                subreddit.display_name,
                description,
                created_dt,
            ),
        )
        if rows:
            return rows[0]["id"]
        return None

    def _search_subreddits_by_keyword(self, keyword: str) -> list:
        def _call():
            results = []
            for sub in self._reddit.subreddits.search(keyword, limit=SEARCH_RESULT_LIMIT):
                results.append(sub)
            return results

        result = self._api_call(_call)
        return result if result is not None else []

    def discover(self) -> list[DiscoveryResult]:
        logger.info("Starting Reddit discovery cycle across %d meta-subreddits", len(META_SUBREDDITS))
        all_results: list[DiscoveryResult] = []
        seen_subreddits: set[str] = set()
        discovered_names: set[str] = set()

        for meta_sub_name in META_SUBREDDITS:
            logger.info("Scanning meta-subreddit: r/%s", meta_sub_name)

            hot_posts = self._api_call(
                lambda name=meta_sub_name: list(
                    self._reddit.subreddit(name).hot(limit=DISCOVERY_HOT_LIMIT)
                )
            )
            if hot_posts:
                mentioned = self._extract_subreddit_names_from_posts(hot_posts)
                discovered_names.update(mentioned)

            rising_posts = self._api_call(
                lambda name=meta_sub_name: list(
                    self._reddit.subreddit(name).rising(limit=DISCOVERY_RISING_LIMIT)
                )
            )
            if rising_posts:
                mentioned = self._extract_subreddit_names_from_posts(rising_posts)
                discovered_names.update(mentioned)

            if meta_sub_name.lower() not in seen_subreddits:
                seen_subreddits.add(meta_sub_name.lower())
                sub_obj = self._api_call(
                    lambda name=meta_sub_name: self._reddit.subreddit(name)
                )
                if sub_obj is not None:
                    try:
                        _ = sub_obj.subscribers
                        confidence = self._compute_confidence(sub_obj)
                        growth = self._determine_growth_indicator(sub_obj)
                        self._store_community(sub_obj)
                        result = DiscoveryResult(
                            source="reddit",
                            raw_title=f"r/{sub_obj.display_name}",
                            confidence=confidence,
                            growth_indicator=growth,
                            category_context=f"meta_subreddit:{meta_sub_name}",
                            metadata={
                                "subreddit": sub_obj.display_name,
                                "subscribers": sub_obj.subscribers or 0,
                                "active_users": sub_obj.accounts_active or 0,
                                "created_utc": sub_obj.created_utc,
                                "description": (sub_obj.public_description or "")[:300],
                            },
                        )
                        all_results.append(result)
                    except Exception as e:
                        logger.warning("Failed to fetch details for r/%s: %s", meta_sub_name, e)

        for sub_name in discovered_names:
            if sub_name.lower() in seen_subreddits:
                continue
            seen_subreddits.add(sub_name.lower())

            sub_obj = self._api_call(
                lambda name=sub_name: self._reddit.subreddit(name)
            )
            if sub_obj is None:
                continue

            try:
                _ = sub_obj.subscribers
            except Exception as e:
                logger.debug("Skipping discovered r/%s (inaccessible): %s", sub_name, e)
                continue

            if (sub_obj.subscribers or 0) < 100:
                continue

            confidence = self._compute_confidence(sub_obj)
            growth = self._determine_growth_indicator(sub_obj)
            self._store_community(sub_obj)

            result = DiscoveryResult(
                source="reddit",
                raw_title=f"r/{sub_obj.display_name}",
                confidence=confidence,
                growth_indicator=growth,
                category_context="discovered_mention",
                metadata={
                    "subreddit": sub_obj.display_name,
                    "subscribers": sub_obj.subscribers or 0,
                    "active_users": sub_obj.accounts_active or 0,
                    "created_utc": sub_obj.created_utc,
                    "description": (sub_obj.public_description or "")[:300],
                },
            )
            all_results.append(result)

        from config.categories import GENRE_SEARCH_QUERIES
        search_keywords = GENRE_SEARCH_QUERIES[:20]
        for keyword in search_keywords:
            found_subs = self._search_subreddits_by_keyword(keyword)
            for sub_obj in found_subs:
                if sub_obj.display_name.lower() in seen_subreddits:
                    continue
                seen_subreddits.add(sub_obj.display_name.lower())

                if (sub_obj.subscribers or 0) < 100:
                    continue

                confidence = self._compute_confidence(sub_obj)
                growth = self._determine_growth_indicator(sub_obj)
                self._store_community(sub_obj)

                result = DiscoveryResult(
                    source="reddit",
                    raw_title=f"r/{sub_obj.display_name}",
                    confidence=confidence,
                    growth_indicator=growth,
                    category_context=f"keyword_search:{keyword}",
                    metadata={
                        "subreddit": sub_obj.display_name,
                        "subscribers": sub_obj.subscribers or 0,
                        "active_users": sub_obj.accounts_active or 0,
                        "created_utc": sub_obj.created_utc,
                        "description": (sub_obj.public_description or "")[:300],
                    },
                )
                all_results.append(result)

        logger.info(
            "Reddit discovery complete: %d subreddits found, %d API requests made",
            len(all_results), self._request_count,
        )
        return all_results

    def _get_communities_for_topic(self, topic_id: int) -> list[dict]:
        rows = execute_query(
            """
            SELECT id, subreddit, display_name
            FROM reddit_community
            WHERE topic_id = %s AND tracked = TRUE
            """,
            (topic_id,),
        )
        return rows

    def _collect_subreddit_metrics(self, subreddit_name: str) -> Optional[dict]:
        sub_obj = self._api_call(
            lambda name=subreddit_name: self._reddit.subreddit(name)
        )
        if sub_obj is None:
            return None

        try:
            subscribers = sub_obj.subscribers or 0
            active_users = sub_obj.accounts_active or 0
        except Exception as e:
            logger.warning("Cannot access r/%s metrics: %s", subreddit_name, e)
            return None

        posts_24h = 0
        comments_24h = 0
        post_scores = []
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)

        new_posts = self._api_call(
            lambda name=subreddit_name: list(
                self._reddit.subreddit(name).new(limit=POSTS_SAMPLE_LIMIT)
            )
        )
        if new_posts:
            for post in new_posts:
                post_dt = datetime.fromtimestamp(post.created_utc, tz=timezone.utc)
                if post_dt >= cutoff:
                    posts_24h += 1
                    comments_24h += post.num_comments
                    post_scores.append(post.score)

        avg_post_score = 0.0
        if post_scores:
            avg_post_score = sum(post_scores) / len(post_scores)

        return {
            "subscribers": subscribers,
            "active_users": active_users,
            "posts_24h": posts_24h,
            "comments_24h": comments_24h,
            "avg_post_score": round(avg_post_score, 2),
        }

    def _store_snapshot(self, community_id: int, metrics: dict, snapshot_date: date):
        execute_write(
            """
            INSERT INTO reddit_snapshot
                (community_id, subscribers, active_users, posts_24h, comments_24h, avg_post_score, snapshot_date)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (community_id, snapshot_date) DO UPDATE SET
                subscribers = EXCLUDED.subscribers,
                active_users = EXCLUDED.active_users,
                posts_24h = EXCLUDED.posts_24h,
                comments_24h = EXCLUDED.comments_24h,
                avg_post_score = EXCLUDED.avg_post_score
            """,
            (
                community_id,
                metrics["subscribers"],
                metrics["active_users"],
                metrics["posts_24h"],
                metrics["comments_24h"],
                metrics["avg_post_score"],
                snapshot_date,
            ),
        )

    def _get_subscriber_growth_7d(self, community_id: int, current_subscribers: int) -> Optional[float]:
        seven_days_ago = date.today() - timedelta(days=7)
        rows = execute_query(
            """
            SELECT subscribers FROM reddit_snapshot
            WHERE community_id = %s AND snapshot_date <= %s
            ORDER BY snapshot_date DESC
            LIMIT 1
            """,
            (community_id, seven_days_ago),
        )
        if not rows or rows[0]["subscribers"] is None:
            return None
        old_subscribers = rows[0]["subscribers"]
        if old_subscribers == 0:
            return None
        return round(((current_subscribers - old_subscribers) / old_subscribers) * 100, 4)

    def measure(self, topic_id: int, topic_slug: str, aliases: list[str]) -> list[MetricResult]:
        logger.info("Measuring Reddit metrics for topic=%s (id=%d)", topic_slug, topic_id)
        today = date.today()

        communities = self._get_communities_for_topic(topic_id)
        if not communities:
            logger.info("No tracked Reddit communities for topic=%s", topic_slug)
            return []

        logger.info("Found %d tracked communities for topic=%s", len(communities), topic_slug)

        total_subscribers = 0
        total_active_users = 0
        total_posts_24h = 0
        total_comments_24h = 0
        community_count = 0
        total_subscriber_growth_7d = 0.0
        growth_communities = 0

        for community in communities:
            community_id = community["id"]
            subreddit_name = community["subreddit"]

            logger.info("Collecting metrics for r/%s (community_id=%d)", subreddit_name, community_id)
            metrics = self._collect_subreddit_metrics(subreddit_name)
            if metrics is None:
                logger.warning("Skipping r/%s: failed to collect metrics", subreddit_name)
                continue

            self._store_snapshot(community_id, metrics, today)
            community_count += 1

            total_subscribers += metrics["subscribers"]
            total_active_users += metrics["active_users"]
            total_posts_24h += metrics["posts_24h"]
            total_comments_24h += metrics["comments_24h"]

            growth = self._get_subscriber_growth_7d(community_id, metrics["subscribers"])
            if growth is not None:
                total_subscriber_growth_7d += growth
                growth_communities += 1

        if community_count == 0:
            logger.info("No community metrics collected for topic=%s", topic_slug)
            return []

        posts_per_day_avg = round(total_posts_24h / community_count, 2)
        comments_per_post_avg = round(
            total_comments_24h / total_posts_24h if total_posts_24h > 0 else 0.0, 2
        )
        avg_subscriber_growth_7d = round(
            total_subscriber_growth_7d / growth_communities if growth_communities > 0 else 0.0, 4
        )

        base_metadata = {
            "topic_slug": topic_slug,
            "community_count": community_count,
            "communities": [c["subreddit"] for c in communities],
        }

        metrics_list = [
            MetricResult(
                source="reddit",
                topic_id=topic_id,
                metric_name="subscriber_count",
                metric_value=float(total_subscribers),
                metadata={**base_metadata},
                snapshot_date=today,
            ),
            MetricResult(
                source="reddit",
                topic_id=topic_id,
                metric_name="subscriber_growth_7d",
                metric_value=float(avg_subscriber_growth_7d),
                metadata={**base_metadata, "growth_communities_counted": growth_communities},
                snapshot_date=today,
            ),
            MetricResult(
                source="reddit",
                topic_id=topic_id,
                metric_name="active_users",
                metric_value=float(total_active_users),
                metadata={**base_metadata},
                snapshot_date=today,
            ),
            MetricResult(
                source="reddit",
                topic_id=topic_id,
                metric_name="posts_per_day_avg",
                metric_value=float(posts_per_day_avg),
                metadata={**base_metadata},
                snapshot_date=today,
            ),
            MetricResult(
                source="reddit",
                topic_id=topic_id,
                metric_name="comments_per_post_avg",
                metric_value=float(comments_per_post_avg),
                metadata={**base_metadata, "total_posts_24h": total_posts_24h, "total_comments_24h": total_comments_24h},
                snapshot_date=today,
            ),
            MetricResult(
                source="reddit",
                topic_id=topic_id,
                metric_name="community_count",
                metric_value=float(community_count),
                metadata={**base_metadata},
                snapshot_date=today,
            ),
        ]

        logger.info(
            "Reddit measurement complete for topic=%s: %d communities, %d subscribers, %d active users",
            topic_slug, community_count, total_subscribers, total_active_users,
        )
        return metrics_list

    def health_check(self) -> dict:
        status = {
            "source": "reddit",
            "healthy": True,
            "rate_limit_requests_per_minute": RATE_LIMIT_REQUESTS,
            "request_count_session": self._request_count,
            "last_successful_call": (
                self._last_successful_call.isoformat()
                if self._last_successful_call
                else None
            ),
            "recent_errors": self._errors[-10:] if self._errors else [],
            "error_count": len(self._errors),
        }

        if not REDDIT_CLIENT_ID or not REDDIT_CLIENT_SECRET:
            status["healthy"] = False
            status["reason"] = "Reddit credentials not configured"
            return status

        try:
            result = self._api_call(lambda: self._reddit.subreddit("test").subscribers)
            if result is None:
                status["healthy"] = False
                status["reason"] = "Reddit API probe call failed"
        except Exception as e:
            status["healthy"] = False
            status["reason"] = f"Health check exception: {e}"

        return status
