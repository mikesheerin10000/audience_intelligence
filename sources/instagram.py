import json
import logging
import time
from collections import defaultdict
from datetime import date, datetime, timezone

from ensembledata.api import EDClient
from ensembledata.api.errors import (
    STATUS_429_RATE_LIMIT_EXCEEDED,
    STATUS_495_UNITS_DEPLETED,
    EDError,
)

from config.settings import ENSEMBLEDATA_API_TOKEN
from db.connection import execute_query, execute_write
from sources.base import BaseSource, DiscoveryResult, MetricResult

logger = logging.getLogger(__name__)

RATE_LIMIT_CODES = {STATUS_429_RATE_LIMIT_EXCEEDED, STATUS_495_UNITS_DEPLETED}

_shared_client = None


def _get_client():
    global _shared_client
    if _shared_client is None:
        _shared_client = EDClient(ENSEMBLEDATA_API_TOKEN)
    return _shared_client


def _get_tracked_groups():
    return execute_query(
        "SELECT id, name, hashtags, topic_id FROM instagram_hashtag_group WHERE tracked = TRUE"
    )


def _already_fetched_today(group_id, snapshot_date):
    rows = execute_query(
        "SELECT 1 FROM instagram_hashtag_daily WHERE group_id = %s AND snapshot_date = %s LIMIT 1",
        (group_id, snapshot_date),
    )
    return bool(rows)


def _upsert_daily(group_id, hashtag, stats, snapshot_date):
    execute_write(
        """
        INSERT INTO instagram_hashtag_daily
            (group_id, hashtag, media_count, post_count, total_likes, total_comments,
             unique_creators, avg_likes, avg_comments, snapshot_date)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (group_id, hashtag, snapshot_date) DO UPDATE SET
            media_count     = EXCLUDED.media_count,
            post_count      = EXCLUDED.post_count,
            total_likes     = EXCLUDED.total_likes,
            total_comments  = EXCLUDED.total_comments,
            unique_creators = EXCLUDED.unique_creators,
            avg_likes       = EXCLUDED.avg_likes,
            avg_comments    = EXCLUDED.avg_comments,
            captured_at     = NOW()
        """,
        (
            group_id,
            hashtag,
            stats.get("media_count", 0),
            stats["post_count"],
            stats["total_likes"],
            stats["total_comments"],
            stats["unique_creators"],
            stats["avg_likes"],
            stats["avg_comments"],
            snapshot_date,
        ),
    )


def _upsert_keyword_daily(topic_id, keyword, stats, snapshot_date, top_posts=None):
    top_posts_json = json.dumps(top_posts) if top_posts else "[]"
    execute_write(
        """
        INSERT INTO instagram_keyword_daily
            (topic_id, keyword, post_count, total_likes, total_comments,
             unique_creators, avg_likes, avg_comments, snapshot_date, top_posts)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
        ON CONFLICT (topic_id, keyword, snapshot_date) DO UPDATE SET
            post_count      = EXCLUDED.post_count,
            total_likes     = EXCLUDED.total_likes,
            total_comments  = EXCLUDED.total_comments,
            unique_creators = EXCLUDED.unique_creators,
            avg_likes       = EXCLUDED.avg_likes,
            avg_comments    = EXCLUDED.avg_comments,
            top_posts       = EXCLUDED.top_posts,
            captured_at     = NOW()
        """,
        (
            topic_id,
            keyword,
            stats["post_count"],
            stats["total_likes"],
            stats["total_comments"],
            stats["unique_creators"],
            stats["avg_likes"],
            stats["avg_comments"],
            snapshot_date,
            top_posts_json,
        ),
    )


def _keyword_already_fetched_today(topic_id, snapshot_date):
    rows = execute_query(
        "SELECT 1 FROM instagram_keyword_daily WHERE topic_id = %s AND snapshot_date = %s LIMIT 1",
        (topic_id, snapshot_date),
    )
    return bool(rows)


def fetch_keyword_posts(keyword):
    client = _get_client()
    result = client.instagram.search(text=keyword)
    data = result.data
    if not data:
        return []
    # search returns mixed results: users, hashtags, places
    # extract what we can use
    if isinstance(data, list):
        return data
    return data.get("items", data.get("results", data.get("data", [])))


def fetch_user_posts(user_id, depth=1):
    client = _get_client()
    result = client.instagram.user_posts(user_id=int(user_id), depth=depth)
    data = result.data
    if not data:
        return []
    if isinstance(data, list):
        posts = data
    elif isinstance(data, dict):
        # Try common response shapes
        posts = (
            data.get("collector", [])
            or data.get("items", [])
            or data.get("posts", [])
            or data.get("data", [])
        )
        if not posts:
            # Dump top-level keys once so we can fix the parser
            logger.info(
                "user_posts(%s) unknown dict shape, keys=%s, sample=%s",
                user_id,
                list(data.keys()),
                str(data)[:300],
            )
    else:
        posts = []
    logger.debug("user_posts(%s): %d items", user_id, len(posts))
    return posts


def fetch_user_info(username):
    client = _get_client()
    result = client.instagram.user_info(username=username)
    data = result.data
    if not data:
        return None
    user = data.get("user", data)
    return {
        "username": user.get("username", username),
        "full_name": user.get("full_name", ""),
        "follower_count": user.get("follower_count", 0),
        "following_count": user.get("following_count", 0),
        "media_count": user.get("media_count", 0),
        "bio": user.get("biography", ""),
        "user_id": user.get("pk", user.get("id")),
    }


def _normalize_post(raw):
    if isinstance(raw, dict):
        user = raw.get("user", {})
        return {
            "id": str(raw.get("pk", raw.get("id", ""))),
            "taken_at": raw.get("taken_at"),
            "caption": (raw.get("caption") or {}).get("text", "")
            if isinstance(raw.get("caption"), dict)
            else (raw.get("caption") or ""),
            "like_count": raw.get("like_count", 0),
            "comment_count": raw.get("comment_count", 0),
            "author": {
                "username": user.get("username", ""),
                "full_name": user.get("full_name", ""),
                "pk": user.get("pk", ""),
            },
            "media_type": raw.get("media_type", 0),
        }
    return {
        "id": "",
        "taken_at": None,
        "caption": "",
        "like_count": 0,
        "comment_count": 0,
        "author": {},
        "media_type": 0,
    }


def aggregate_posts_by_date(posts):
    by_date = defaultdict(list)
    for post in posts:
        taken_at = post.get("taken_at")
        if not taken_at:
            continue
        try:
            ts = int(taken_at)
            dt = datetime.fromtimestamp(ts, tz=timezone.utc).date()
        except (ValueError, TypeError, OSError):
            try:
                dt = datetime.fromisoformat(str(taken_at)).date()
            except ValueError:
                continue
        by_date[dt].append(post)

    daily_stats = {}
    for dt, day_posts in sorted(by_date.items()):
        creators = set()
        total_likes = 0
        total_comments = 0
        for p in day_posts:
            total_likes += int(p.get("like_count") or 0)
            total_comments += int(p.get("comment_count") or 0)
            author = p.get("author") or {}
            author_id = author.get("username") or author.get("pk") or ""
            if author_id:
                creators.add(str(author_id))

        count = len(day_posts)
        daily_stats[dt] = {
            "post_count": count,
            "total_likes": total_likes,
            "total_comments": total_comments,
            "unique_creators": len(creators),
            "avg_likes": total_likes / count if count else 0,
            "avg_comments": total_comments / count if count else 0,
        }
    return daily_stats


def get_top_posts(posts, n=5):
    scored = []
    for p in posts:
        likes = int(p.get("like_count") or 0)
        comments = int(p.get("comment_count") or 0)
        author = p.get("author") or {}
        caption = p.get("caption") or ""
        scored.append(
            {
                "id": str(p.get("id", "")),
                "author": author.get("username", ""),
                "caption": caption[:200],
                "likes": likes,
                "comments": comments,
            }
        )
    scored.sort(key=lambda x: x["likes"], reverse=True)
    return scored[:n]


def fetch_hashtag_recent_posts(hashtag):
    client = _get_client()
    # Use search to find content related to this hashtag
    result = client.instagram.search(text=hashtag)
    data = result.data
    if not data:
        return []

    # The search endpoint returns hashtags, users, and places
    # Extract hashtag info for volume metrics
    raw_items = []
    if isinstance(data, dict):
        # Look for hashtag results with media counts
        hashtags = data.get("hashtags", [])
        users = data.get("users", [])
        places = data.get("places", [])
        raw_items = hashtags + users + places
        if not raw_items:
            # Flat result structure
            raw_items = data.get("items", data.get("results", []))
    elif isinstance(data, list):
        raw_items = data

    return raw_items


def _post_date(post):
    taken_at = post.get("taken_at")
    if not taken_at:
        return None
    try:
        return datetime.fromtimestamp(int(taken_at), tz=timezone.utc).date()
    except (ValueError, TypeError, OSError):
        return None


def _caption_matches_hashtag(caption, hashtag):
    import re

    tag = hashtag.lower().replace("#", "")
    text = caption.lower()
    if f"#{tag}" in text:
        return True
    return bool(re.search(r"\b" + re.escape(tag) + r"\b", text))


def _sample_posts_from_search(search_results, max_users=3, depth=1, hashtag=None):
    all_posts = []
    users_sampled = 0
    seen_users = set()
    for item in search_results:
        user = item.get("user", {})
        user_id = user.get("pk")
        if not user_id or user_id in seen_users:
            continue
        seen_users.add(user_id)
        try:
            raw_posts = fetch_user_posts(user_id, depth=depth)
            logger.info(
                "  user %s (%s): %d raw posts returned",
                user_id,
                user.get("username", "?"),
                len(raw_posts),
            )
            normalized = [_normalize_post(p) for p in raw_posts]
            # Don't filter by hashtag caption match -- the search already
            # ensures these users are relevant to the hashtag.  Filtering
            # by caption was too strict and produced zero engagement samples.
            valid = [p for p in normalized if p.get("taken_at")]
            all_posts.extend(valid)
            users_sampled += 1
        except EDError as e:
            if e.status_code in RATE_LIMIT_CODES:
                raise
            logger.debug("Failed to fetch posts for user %s: %s", user_id, e)
        except Exception as e:
            logger.debug("Failed to fetch posts for user %s: %s", user_id, e)
        if users_sampled >= max_users:
            break
        time.sleep(0.5)
    return all_posts


def _extract_hashtag_metrics(hashtag, search_results):
    for item in search_results:
        ht = item.get("hashtag", {})
        name = ht.get("name", "")
        if name.lower().replace("#", "") == hashtag.lower().replace("#", ""):
            media_count = ht.get("media_count", 0)
            return {"media_count": media_count, "name": name}
    return None


class InstagramSource(BaseSource):
    def discover(self) -> list[DiscoveryResult]:
        groups = _get_tracked_groups()
        today = date.today()
        results = []

        for group in groups:
            if _already_fetched_today(group["id"], today):
                logger.info(
                    "IG group '%s' already fetched today, skipping", group["name"]
                )
                continue

            for hashtag in group["hashtags"]:
                logger.info(
                    "Searching IG hashtag #%s for group '%s'", hashtag, group["name"]
                )
                try:
                    search_data = fetch_hashtag_recent_posts(hashtag)
                    ht_metrics = _extract_hashtag_metrics(hashtag, search_data)
                    media_count = ht_metrics["media_count"] if ht_metrics else 0

                    # Sample user posts filtered to this hashtag
                    all_posts = _sample_posts_from_search(search_data, hashtag=hashtag)

                    if all_posts:
                        daily = aggregate_posts_by_date(all_posts)
                        for dt, day_stats in daily.items():
                            day_stats["media_count"] = media_count
                            _upsert_daily(group["id"], hashtag, day_stats, dt)
                        logger.info(
                            "  #%s: media_count=%d, %d posts sampled -> %d daily rows",
                            hashtag,
                            media_count,
                            len(all_posts),
                            len(daily),
                        )
                    elif media_count:
                        # No post samples but we have the hashtag volume metric
                        _upsert_daily(
                            group["id"],
                            hashtag,
                            {
                                "media_count": media_count,
                                "post_count": 0,
                                "total_likes": 0,
                                "total_comments": 0,
                                "unique_creators": 0,
                                "avg_likes": 0,
                                "avg_comments": 0,
                            },
                            today,
                        )
                        logger.info(
                            "  #%s: media_count=%d (no post samples)",
                            hashtag,
                            media_count,
                        )
                    else:
                        logger.info("  #%s: no data found", hashtag)

                except EDError as e:
                    if e.status_code in RATE_LIMIT_CODES:
                        logger.warning("IG rate limited, stopping discover early")
                        return results
                    logger.error("Failed to search IG #%s: %s", hashtag, e)
                except Exception as e:
                    logger.error("Failed to search IG #%s: %s", hashtag, e)
                time.sleep(1)

            results.append(
                DiscoveryResult(
                    source="instagram",
                    raw_title=group["name"],
                    confidence=0.5,
                    growth_indicator=None,
                    category_context="instagram_hashtag_group",
                    metadata={"group_id": group["id"]},
                )
            )

            # Keyword search for groups linked to a topic
            topic_id = group.get("topic_id")
            if topic_id and not _keyword_already_fetched_today(topic_id, today):
                topic_rows = execute_query(
                    "SELECT display_name FROM topic WHERE id = %s", [topic_id]
                )
                if topic_rows:
                    keyword = topic_rows[0]["display_name"]
                    logger.info(
                        "IG keyword search '%s' for topic_id=%d", keyword, topic_id
                    )
                    try:
                        kw_results = fetch_keyword_posts(keyword)
                        if kw_results:
                            kw_posts = _sample_posts_from_search(kw_results)
                            if kw_posts:
                                kw_daily = aggregate_posts_by_date(kw_posts)
                                for dt, stats in kw_daily.items():
                                    top = get_top_posts(
                                        [p for p in kw_posts if _post_date(p) == dt],
                                        n=3,
                                    )
                                    _upsert_keyword_daily(
                                        topic_id, keyword, stats, dt, top_posts=top
                                    )
                                logger.info(
                                    "  keyword '%s': %d posts -> %d daily rows",
                                    keyword,
                                    len(kw_posts),
                                    len(kw_daily),
                                )
                            else:
                                users_found = sum(
                                    1
                                    for item in kw_results
                                    if (item.get("user") or {}).get("username")
                                )
                                _upsert_keyword_daily(
                                    topic_id,
                                    keyword,
                                    {
                                        "post_count": len(kw_results),
                                        "total_likes": 0,
                                        "total_comments": 0,
                                        "unique_creators": users_found,
                                        "avg_likes": 0,
                                        "avg_comments": 0,
                                    },
                                    today,
                                )
                                logger.info(
                                    "  keyword '%s': %d search results",
                                    keyword,
                                    len(kw_results),
                                )
                    except EDError as e:
                        if e.status_code in RATE_LIMIT_CODES:
                            logger.warning("IG rate limited, stopping discover early")
                            return results
                        logger.error(
                            "IG keyword search failed for '%s': %s", keyword, e
                        )
                    except Exception as e:
                        logger.error(
                            "IG keyword search failed for '%s': %s", keyword, e
                        )
                    time.sleep(1)

        return results

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        rows = execute_query(
            """
            SELECT ihg.id, ihg.name, ihg.hashtags
            FROM instagram_hashtag_group ihg
            WHERE ihg.topic_id = %s AND ihg.tracked = TRUE
            """,
            [topic_id],
        )
        if not rows:
            return []

        today = date.today()
        results = []

        for group in rows:
            agg = execute_query(
                """
                SELECT AVG(post_count) as posts,
                       AVG(avg_likes) as avg_likes,
                       AVG(avg_comments) as avg_comments,
                       AVG(unique_creators) as creators,
                       AVG(media_count) as media_count
                FROM instagram_hashtag_daily
                WHERE group_id = %s AND snapshot_date = %s
                """,
                (group["id"], today),
            )
            if not agg or (not agg[0]["posts"] and not agg[0]["media_count"]):
                continue

            row = agg[0]
            metrics = [
                ("media_count", float(row["media_count"] or 0)),
                ("posts_per_day", float(row["posts"] or 0)),
                ("avg_likes", float(row["avg_likes"] or 0)),
                ("avg_comments", float(row["avg_comments"] or 0)),
                ("unique_creators", float(row["creators"] or 0)),
            ]
            for metric_name, value in metrics:
                mr = MetricResult(
                    source="instagram",
                    topic_id=topic_id,
                    metric_name=metric_name,
                    metric_value=value,
                    metadata={"group_id": group["id"], "group_name": group["name"]},
                    snapshot_date=today,
                )
                results.append(mr)
                execute_write(
                    """
                    INSERT INTO signal_snapshot
                        (topic_id, source, metric_name, metric_value, metadata, snapshot_date)
                    VALUES (%s, %s, %s, %s, %s::jsonb, %s)
                    ON CONFLICT (topic_id, source, metric_name, snapshot_date)
                    DO UPDATE SET
                        metric_value = EXCLUDED.metric_value,
                        metadata     = EXCLUDED.metadata,
                        captured_at  = NOW()
                    """,
                    (
                        topic_id,
                        "instagram",
                        metric_name,
                        value,
                        json.dumps(mr.metadata),
                        today,
                    ),
                )

        return results

    def health_check(self) -> dict:
        status = {
            "source": "instagram",
            "healthy": False,
            "checked_at": date.today().isoformat(),
        }
        if not ENSEMBLEDATA_API_TOKEN:
            status["error"] = "ENSEMBLEDATA_API_TOKEN not set"
            return status
        try:
            client = _get_client()
            result = client.instagram.search(text="bookstagram")
            if result.data:
                status["healthy"] = True
            else:
                status["error"] = "Empty response"
        except Exception as e:
            status["error"] = str(e)
        return status
