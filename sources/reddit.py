import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import requests

from config.categories import META_SUBREDDITS
from db.connection import execute_query, execute_write
from sources.base import BaseSource, DiscoveryResult, MetricResult

logger = logging.getLogger(__name__)

REDDIT_BASE_URL = "https://www.reddit.com"
USER_AGENT = "audience-intelligence:v1.0 (trend analysis bot)"
REQUEST_DELAY = 2.0
REQUEST_TIMEOUT = 15
MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 2.0
DISCOVERY_POST_LIMIT = 25
SEARCH_RESULT_LIMIT = 10
POSTS_SAMPLE_LIMIT = 100

_COMMON_WORDS = frozenset(
    {
        "all",
        "and",
        "are",
        "but",
        "can",
        "com",
        "did",
        "for",
        "from",
        "get",
        "got",
        "had",
        "has",
        "have",
        "her",
        "here",
        "his",
        "how",
        "its",
        "just",
        "let",
        "like",
        "made",
        "make",
        "may",
        "more",
        "most",
        "new",
        "not",
        "now",
        "off",
        "one",
        "only",
        "ore",
        "other",
        "our",
        "out",
        "over",
        "own",
        "per",
        "put",
        "run",
        "say",
        "she",
        "some",
        "still",
        "such",
        "than",
        "that",
        "the",
        "them",
        "then",
        "they",
        "this",
        "too",
        "top",
        "two",
        "use",
        "very",
        "was",
        "way",
        "well",
        "were",
        "what",
        "when",
        "who",
        "why",
        "will",
        "with",
        "you",
        "your",
        "also",
        "been",
        "best",
        "both",
        "come",
        "each",
        "even",
        "first",
        "going",
        "good",
        "gore",
        "into",
        "keep",
        "know",
        "last",
        "long",
        "much",
        "must",
        "need",
        "next",
        "once",
        "part",
        "same",
        "take",
        "tell",
        "these",
        "thing",
        "those",
        "time",
        "want",
        "week",
        "where",
        "which",
        "while",
        "work",
        "would",
        "year",
        "about",
        "after",
        "back",
        "being",
        "could",
        "down",
        "every",
        "great",
        "help",
        "home",
        "look",
        "many",
        "never",
        "people",
        "really",
        "right",
        "should",
        "start",
        "think",
        "through",
        "under",
        "world",
        "before",
        "between",
        "national",
        "stocking",
        "categories",
        "window",
    }
)


class RedditSource(BaseSource):
    def __init__(self):
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": USER_AGENT})
        self._request_count = 0
        self._errors: list[dict] = []
        self._last_request_time = 0.0
        self._consecutive_429s = 0

    def _throttle(self):
        elapsed = time.monotonic() - self._last_request_time
        if elapsed < REQUEST_DELAY:
            time.sleep(REQUEST_DELAY - elapsed)
        self._last_request_time = time.monotonic()

    def _get_json(self, path, params=None):
        for attempt in range(MAX_RETRIES):
            self._throttle()
            url = f"{REDDIT_BASE_URL}{path}"
            try:
                resp = self._session.get(url, params=params, timeout=REQUEST_TIMEOUT)
                self._request_count += 1
                if resp.status_code == 200:
                    self._consecutive_429s = 0
                    return resp.json()
                if resp.status_code == 429:
                    self._consecutive_429s = self._consecutive_429s + 1
                    wait = min(120, 10 * self._consecutive_429s)
                    logger.warning(
                        "Rate limited (429), sleeping %ds (attempt %d/%d, streak=%d)",
                        wait,
                        attempt + 1,
                        MAX_RETRIES,
                        self._consecutive_429s,
                    )
                    time.sleep(wait)
                    continue
                if resp.status_code in (403, 404):
                    logger.warning(
                        "Reddit returned %d for %s, skipping", resp.status_code, path
                    )
                    return None
                logger.error(
                    "Reddit returned %d for %s (attempt %d/%d)",
                    resp.status_code,
                    path,
                    attempt + 1,
                    MAX_RETRIES,
                )
                if attempt < MAX_RETRIES - 1:
                    time.sleep(RETRY_BACKOFF_BASE**attempt)
                    continue
                return None
            except requests.RequestException as e:
                self._errors.append(
                    {
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "message": str(e),
                        "attempt": attempt + 1,
                    }
                )
                logger.error(
                    "Reddit request failed (attempt %d/%d): %s",
                    attempt + 1,
                    MAX_RETRIES,
                    e,
                )
                if attempt < MAX_RETRIES - 1:
                    time.sleep(RETRY_BACKOFF_BASE**attempt)
                    continue
                return None
        return None

    def _get_subreddit_about(self, subreddit_name) -> Optional[dict]:
        data = self._get_json(f"/r/{subreddit_name}/about.json")
        if data and data.get("kind") == "t5" and "data" in data:
            return data["data"]
        return None

    def _get_subreddit_posts(
        self, subreddit_name, sort="hot", limit=DISCOVERY_POST_LIMIT
    ) -> list[dict]:
        data = self._get_json(
            f"/r/{subreddit_name}/{sort}.json", params={"limit": limit}
        )
        if data and "data" in data:
            return [
                child["data"]
                for child in data["data"].get("children", [])
                if child.get("kind") == "t3"
            ]
        return []

    def search_subreddit_posts(self, subreddit, query, max_pages=10) -> list[dict]:
        quoted = f'"{query}"' if " " in query and not query.startswith('"') else query
        posts = []
        after = None
        for page in range(max_pages):
            params = {
                "q": quoted,
                "restrict_sr": "on",
                "sort": "new",
                "limit": 100,
                "t": "all",
            }
            if after:
                params["after"] = after
            data = self._get_json(f"/r/{subreddit}/search.json", params=params)
            if not data or "data" not in data:
                break
            children = data["data"].get("children", [])
            if not children:
                break
            for child in children:
                if child.get("kind") == "t3":
                    posts.append(child["data"])
            after = data["data"].get("after")
            if not after:
                break
            logger.info(
                "  page %d: %d posts so far (after=%s)",
                page + 1,
                len(posts),
                after[:20] if after else "",
            )
        logger.info(
            "Fetched %d posts from r/%s for query '%s'", len(posts), subreddit, query
        )
        return posts

    def _search_subreddits(self, query, limit=SEARCH_RESULT_LIMIT) -> list[dict]:
        data = self._get_json(
            "/subreddits/search.json", params={"q": query, "limit": limit}
        )
        if data and "data" in data:
            return [
                child["data"]
                for child in data["data"].get("children", [])
                if child.get("kind") == "t5"
            ]
        return []

    def _search_posts(self, query, limit=25, time_filter="week") -> list[dict]:
        quoted = f'"{query}"' if " " in query and not query.startswith('"') else query
        data = self._get_json(
            "/search.json",
            params={"q": quoted, "limit": limit, "sort": "relevance", "t": time_filter},
        )
        if data and "data" in data:
            return [
                child["data"]
                for child in data["data"].get("children", [])
                if child.get("kind") == "t3"
            ]
        return []

    def _extract_subreddit_names_from_posts(self, posts: list[dict]) -> set[str]:
        names = set()
        for post in posts:
            title = post.get("title", "")
            body = post.get("selftext", "")
            text = title + " " + body
            mentions = re.findall(
                r"(?<![/\w])r/([a-zA-Z][a-zA-Z0-9_]{2,20})(?![/\w])", text
            )
            names.update(m for m in mentions if m.lower() not in _COMMON_WORDS)
        return names

    def _extract_subreddits_from_posts(self, posts: list[dict]) -> set[str]:
        return {post["subreddit"] for post in posts if post.get("subreddit")}

    def _compute_confidence(self, about: dict) -> float:
        score = 0.0
        subscribers = about.get("subscribers") or 0
        active = about.get("accounts_active") or about.get("active_user_count") or 0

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

        created_utc = about.get("created_utc")
        if created_utc:
            created_dt = datetime.fromtimestamp(created_utc, tz=timezone.utc)
            age_days = (datetime.now(timezone.utc) - created_dt).days
            if age_days < 90:
                score += 0.2
            elif age_days < 365:
                score += 0.1

        return min(1.0, max(0.0, round(score, 3)))

    def _determine_growth_indicator(self, about: dict) -> Optional[str]:
        subscribers = about.get("subscribers") or 0
        active = about.get("accounts_active") or about.get("active_user_count") or 0

        if subscribers == 0:
            return None

        active_ratio = active / subscribers
        created_utc = about.get("created_utc")
        if created_utc:
            created_dt = datetime.fromtimestamp(created_utc, tz=timezone.utc)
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

    def _store_community(self, about: dict) -> Optional[int]:
        display_name = about.get("display_name", "")
        if not display_name:
            return None
        created_utc = about.get("created_utc")
        created_dt = (
            datetime.fromtimestamp(created_utc, tz=timezone.utc)
            if created_utc
            else None
        )
        description = (about.get("public_description") or "")[:1000]

        rows = execute_write(
            """
            INSERT INTO reddit_community (subreddit, display_name, description, created_utc)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (subreddit) DO UPDATE SET
                display_name = EXCLUDED.display_name,
                description = EXCLUDED.description
            RETURNING id
            """,
            (display_name, display_name, description, created_dt),
        )
        if rows:
            return rows[0]["id"]
        return None

    def _process_subreddit(
        self, sub_name, seen, category_context
    ) -> Optional[DiscoveryResult]:
        if sub_name.lower() in seen:
            return None
        seen.add(sub_name.lower())

        about = self._get_subreddit_about(sub_name)
        if about is None:
            return None

        subscribers = about.get("subscribers") or 0
        if subscribers < 100:
            return None

        confidence = self._compute_confidence(about)
        growth = self._determine_growth_indicator(about)
        self._store_community(about)

        active = about.get("accounts_active") or about.get("active_user_count") or 0
        return DiscoveryResult(
            source="reddit",
            raw_title=f"r/{about.get('display_name', sub_name)}",
            confidence=confidence,
            growth_indicator=growth,
            category_context=category_context,
            metadata={
                "subreddit": about.get("display_name", sub_name),
                "subscribers": subscribers,
                "active_users": active,
                "created_utc": about.get("created_utc"),
                "description": (about.get("public_description") or "")[:300],
            },
        )

    def _get_active_topic_slugs(self) -> list[str]:
        rows = execute_query(
            "SELECT slug, display_name FROM topic WHERE status IN ('active', 'watching') ORDER BY id"
        )
        return [r["slug"] for r in rows] + [r["display_name"] for r in rows]

    def discover(self) -> list[DiscoveryResult]:
        logger.info(
            "Starting Reddit discovery cycle across %d meta-subreddits",
            len(META_SUBREDDITS),
        )
        all_results: list[DiscoveryResult] = []
        seen: set[str] = set()
        discovered_names: set[str] = set()

        for meta_sub_name in META_SUBREDDITS:
            logger.info("Scanning meta-subreddit: r/%s", meta_sub_name)

            hot_posts = self._get_subreddit_posts(meta_sub_name, sort="hot")
            if hot_posts:
                discovered_names.update(
                    self._extract_subreddit_names_from_posts(hot_posts)
                )

            result = self._process_subreddit(
                meta_sub_name, seen, f"meta_subreddit:{meta_sub_name}"
            )
            if result:
                all_results.append(result)

        for sub_name in discovered_names:
            result = self._process_subreddit(sub_name, seen, "discovered_mention")
            if result:
                all_results.append(result)

        if self._consecutive_429s >= 3:
            logger.warning("Skipping topic search phase: too many consecutive 429s")
        else:
            self._topic_search(all_results, seen)

        logger.info(
            "Reddit discovery complete: %d subreddits found, %d requests made",
            len(all_results),
            self._request_count,
        )
        return all_results

    def _topic_search(self, all_results, seen):
        topic_slugs = self._get_active_topic_slugs()
        for slug in topic_slugs:
            if self._consecutive_429s >= 3:
                logger.warning("Aborting topic search: rate limited")
                break
            search_term = slug.replace("-", " ")
            logger.info("Searching Reddit for topic: %s", search_term)

            posts = self._search_posts(search_term, limit=25, time_filter="week")
            if posts:
                post_subreddits = self._extract_subreddits_from_posts(posts)
                for sub_name in post_subreddits:
                    result = self._process_subreddit(
                        sub_name, seen, f"topic_search:{slug}"
                    )
                    if result:
                        all_results.append(result)

            found_subs = self._search_subreddits(search_term, limit=5)
            for sub_data in found_subs:
                sub_name = sub_data.get("display_name", "")
                if not sub_name:
                    continue
                result = self._process_subreddit(sub_name, seen, f"topic_search:{slug}")
                if result:
                    all_results.append(result)

    def _get_communities_for_topic(self, topic_id: int) -> list[dict]:
        return execute_query(
            "SELECT id, subreddit, display_name FROM reddit_community WHERE topic_id = %s AND tracked = TRUE",
            (topic_id,),
        )

    def _collect_subreddit_metrics(self, subreddit_name: str) -> Optional[dict]:
        about = self._get_subreddit_about(subreddit_name)
        if about is None:
            return None

        subscribers = about.get("subscribers") or 0
        active_users = (
            about.get("accounts_active") or about.get("active_user_count") or 0
        )

        posts_24h = 0
        comments_24h = 0
        post_scores = []
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)

        new_posts = self._get_subreddit_posts(
            subreddit_name, sort="new", limit=POSTS_SAMPLE_LIMIT
        )
        for post in new_posts:
            created_utc = post.get("created_utc")
            if created_utc:
                post_dt = datetime.fromtimestamp(created_utc, tz=timezone.utc)
                if post_dt >= cutoff:
                    posts_24h += 1
                    comments_24h += post.get("num_comments", 0)
                    post_scores.append(post.get("score", 0))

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

    def _get_subscriber_growth_7d(
        self, community_id: int, current_subscribers: int
    ) -> Optional[float]:
        seven_days_ago = date.today() - timedelta(days=7)
        rows = execute_query(
            "SELECT subscribers FROM reddit_snapshot "
            "WHERE community_id = %s AND snapshot_date <= %s "
            "ORDER BY snapshot_date DESC LIMIT 1",
            (community_id, seven_days_ago),
        )
        if not rows or rows[0]["subscribers"] is None:
            return None
        old_subscribers = rows[0]["subscribers"]
        if old_subscribers == 0:
            return None
        return round(
            ((current_subscribers - old_subscribers) / old_subscribers) * 100, 4
        )

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        logger.info(
            "Measuring Reddit metrics for topic=%s (id=%d)", topic_slug, topic_id
        )
        today = date.today()

        communities = self._get_communities_for_topic(topic_id)
        if not communities:
            logger.info("No tracked Reddit communities for topic=%s", topic_slug)
            return []

        logger.info(
            "Found %d tracked communities for topic=%s", len(communities), topic_slug
        )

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

            logger.info(
                "Collecting metrics for r/%s (community_id=%d)",
                subreddit_name,
                community_id,
            )
            metrics = self._collect_subreddit_metrics(subreddit_name)
            if metrics is None:
                logger.warning(
                    "Skipping r/%s: failed to collect metrics", subreddit_name
                )
                continue

            self._store_snapshot(community_id, metrics, today)
            community_count += 1

            total_subscribers += metrics["subscribers"]
            total_active_users += metrics["active_users"]
            total_posts_24h += metrics["posts_24h"]
            total_comments_24h += metrics["comments_24h"]

            growth = self._get_subscriber_growth_7d(
                community_id, metrics["subscribers"]
            )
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
            total_subscriber_growth_7d / growth_communities
            if growth_communities > 0
            else 0.0,
            4,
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
                metadata={
                    **base_metadata,
                    "growth_communities_counted": growth_communities,
                },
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
                metadata={
                    **base_metadata,
                    "total_posts_24h": total_posts_24h,
                    "total_comments_24h": total_comments_24h,
                },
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
            topic_slug,
            community_count,
            total_subscribers,
            total_active_users,
        )
        return metrics_list

    def health_check(self) -> dict:
        status = {
            "source": "reddit",
            "healthy": False,
            "request_count_session": self._request_count,
            "recent_errors": self._errors[-10:] if self._errors else [],
        }

        about = self._get_subreddit_about("test")
        if about is not None:
            status["healthy"] = True
            status["probe_subscribers"] = about.get("subscribers")
        else:
            status["reason"] = "Failed to fetch r/test"

        return status
