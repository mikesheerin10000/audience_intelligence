import logging
import re
import time
from collections import defaultdict
from datetime import date, datetime, timezone

from ensembledata.api import EDClient

from config.settings import (
    ENSEMBLEDATA_API_TOKEN,
    TIKTOK_COMMENT_MAX_PER_POST,
    TIKTOK_COMMENT_POSTS_PER_GROUP,
    TIKTOK_HASHTAG_MAX_CURSOR,
    TIKTOK_STORED_POSTS_LIMIT,
)
from db.connection import execute_batch, execute_query, execute_write
from sources.base import BaseSource, DiscoveryResult, MetricResult
from sources.social_helpers import (
    already_fetched_today as _already_fetched_today_impl,
)
from sources.social_helpers import (
    ed_sleep as _ed_sleep,
)
from sources.social_helpers import (
    keyword_already_fetched_today as _keyword_already_fetched_today_impl,
)

logger = logging.getLogger(__name__)


def _get_tracked_groups():
    return execute_query(
        "SELECT id, name, hashtags FROM tiktok_hashtag_group WHERE tracked = TRUE"
    )


def _already_fetched_today(group_id, snapshot_date, expected_hashtags=None):
    return _already_fetched_today_impl(
        "tiktok_hashtag_daily", group_id, snapshot_date, expected_hashtags
    )


def _upsert_daily(group_id, hashtag, stats, snapshot_date):
    execute_write(
        """
        INSERT INTO tiktok_hashtag_daily
            (group_id, hashtag, post_count, total_views, total_likes,
             total_shares, total_comments, unique_creators, avg_views, avg_likes,
             snapshot_date)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (group_id, hashtag, snapshot_date) DO UPDATE SET
            post_count      = EXCLUDED.post_count,
            total_views     = EXCLUDED.total_views,
            total_likes     = EXCLUDED.total_likes,
            total_shares    = EXCLUDED.total_shares,
            total_comments  = EXCLUDED.total_comments,
            unique_creators = EXCLUDED.unique_creators,
            avg_views       = EXCLUDED.avg_views,
            avg_likes       = EXCLUDED.avg_likes,
            captured_at     = NOW()
        """,
        (
            group_id,
            hashtag,
            stats["post_count"],
            stats["total_views"],
            stats["total_likes"],
            stats["total_shares"],
            stats["total_comments"],
            stats["unique_creators"],
            stats["avg_views"],
            stats["avg_likes"],
            snapshot_date,
        ),
    )


def fetch_post_comments(post_id, max_comments=30):
    client = EDClient(ENSEMBLEDATA_API_TOKEN)
    try:
        result = client.tiktok.post_comments(aweme_id=str(post_id), count=max_comments)
    except Exception as e:
        logger.warning("Failed to fetch comments for post %s: %s", post_id, e)
        return []
    data = result.data
    if not data:
        return []
    raw_comments = data if isinstance(data, list) else data.get("comments", [])
    comments = []
    for c in raw_comments:
        text = c.get("text") or c.get("comment") or ""
        if text.strip():
            comments.append(
                {"text": text, "user": c.get("user", {}).get("unique_id", "")}
            )
    return comments[:max_comments]


def fetch_keyword_posts(keyword, period="7"):
    client = EDClient(ENSEMBLEDATA_API_TOKEN)
    result = client.tiktok.keyword_search(keyword=keyword, period=period)
    data = result.data
    if not data:
        return []
    if isinstance(data, list):
        raw_posts = data
    else:
        raw_posts = (
            data.get("aweme_list") or data.get("posts") or data.get("data") or []
        )
    return [_normalize_post(p) for p in raw_posts]


def fetch_creator_info(username):
    client = EDClient(ENSEMBLEDATA_API_TOKEN)
    result = client.tiktok.user_info_from_username(username=username)
    data = result.data
    if not data:
        return None
    user = data.get("userInfo", {}).get("user", data)
    stats = data.get("userInfo", {}).get("stats", {})
    return {
        "username": user.get("uniqueId", username),
        "nickname": user.get("nickname", ""),
        "follower_count": stats.get("followerCount", 0),
        "following_count": stats.get("followingCount", 0),
        "like_count": stats.get("heartCount", stats.get("heart", 0)),
        "video_count": stats.get("videoCount", 0),
        "bio": user.get("signature", ""),
    }


def _upsert_creator(profile):
    rows = execute_write(
        """
        INSERT INTO tiktok_creator
            (username, nickname, follower_count, following_count, like_count, video_count, bio, last_fetched)
        VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
        ON CONFLICT (username) DO UPDATE SET
            nickname        = EXCLUDED.nickname,
            follower_count  = EXCLUDED.follower_count,
            following_count = EXCLUDED.following_count,
            like_count      = EXCLUDED.like_count,
            video_count     = EXCLUDED.video_count,
            bio             = EXCLUDED.bio,
            last_fetched    = NOW()
        RETURNING id
        """,
        (
            profile["username"],
            profile["nickname"],
            profile["follower_count"],
            profile["following_count"],
            profile["like_count"],
            profile["video_count"],
            profile["bio"],
        ),
    )
    return rows[0]["id"] if rows else None


def _upsert_creator_topic(
    creator_id, group_id, post_count, total_views, first_seen, last_seen
):
    execute_write(
        """
        INSERT INTO tiktok_creator_topic
            (creator_id, group_id, post_count, total_views, first_seen, last_seen)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (creator_id, group_id) DO UPDATE SET
            post_count  = EXCLUDED.post_count,
            total_views = EXCLUDED.total_views,
            first_seen  = LEAST(tiktok_creator_topic.first_seen, EXCLUDED.first_seen),
            last_seen   = GREATEST(tiktok_creator_topic.last_seen, EXCLUDED.last_seen)
        """,
        (creator_id, group_id, post_count, total_views, first_seen, last_seen),
    )


def discover_top_creators(group_id, limit=10):
    rows = execute_query(
        """
        SELECT author_id,
               COUNT(*) as post_count,
               SUM(play_count) as total_views,
               MIN(post_date) as first_seen,
               MAX(post_date) as last_seen
        FROM tiktok_post
        WHERE group_id = %s AND author_id != ''
        GROUP BY author_id
        ORDER BY total_views DESC
        LIMIT %s
        """,
        (group_id, limit),
    )
    results = []
    for row in rows:
        username = row["author_id"]
        try:
            profile = fetch_creator_info(username)
        except Exception as e:
            logger.warning("Failed to fetch creator info for @%s: %s", username, e)
            continue
        if not profile:
            continue
        creator_id = _upsert_creator(profile)
        if creator_id:
            _upsert_creator_topic(
                creator_id,
                group_id,
                row["post_count"],
                row["total_views"] or 0,
                row["first_seen"],
                row["last_seen"],
            )
            profile["creator_id"] = creator_id
            profile["post_count"] = row["post_count"]
            profile["total_views"] = row["total_views"] or 0
            results.append(profile)
        _ed_sleep(0.5)
    return results


def _upsert_keyword_daily(topic_id, keyword, stats, snapshot_date, top_posts=None):
    import json as _json

    top_posts_json = _json.dumps(top_posts) if top_posts else "[]"
    execute_write(
        """
        INSERT INTO tiktok_keyword_daily
            (topic_id, keyword, post_count, total_views, total_likes,
             total_shares, total_comments, unique_creators, avg_views, avg_likes,
             snapshot_date, top_posts)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
        ON CONFLICT (topic_id, keyword, snapshot_date) DO UPDATE SET
            post_count      = EXCLUDED.post_count,
            total_views     = EXCLUDED.total_views,
            total_likes     = EXCLUDED.total_likes,
            total_shares    = EXCLUDED.total_shares,
            total_comments  = EXCLUDED.total_comments,
            unique_creators = EXCLUDED.unique_creators,
            avg_views       = EXCLUDED.avg_views,
            avg_likes       = EXCLUDED.avg_likes,
            top_posts       = EXCLUDED.top_posts,
            captured_at     = NOW()
        """,
        (
            topic_id,
            keyword,
            stats["post_count"],
            stats["total_views"],
            stats["total_likes"],
            stats["total_shares"],
            stats["total_comments"],
            stats["unique_creators"],
            stats["avg_views"],
            stats["avg_likes"],
            snapshot_date,
            top_posts_json,
        ),
    )


def _keyword_already_fetched_today(topic_id, snapshot_date):
    return _keyword_already_fetched_today_impl(
        "tiktok_keyword_daily", topic_id, snapshot_date
    )


DEFAULT_MAX_CURSOR = TIKTOK_HASHTAG_MAX_CURSOR


def _normalize_post(raw):
    # Unwrap aweme_info wrapper if present (keyword search format)
    inner = raw.get("aweme_info") or raw

    # Format 1: itemInfos/authorInfos (full_hashtag_search scraper format)
    item = inner.get("itemInfos") or {}
    if item:
        author = inner.get("authorInfos") or {}
        return {
            "id": item.get("id", ""),
            "createTime": item.get("createTime"),
            "desc": item.get("text", ""),
            "stats": {
                "playCount": item.get("playCount", 0),
                "diggCount": item.get("diggCount", 0),
                "shareCount": item.get("shareCount", 0),
                "commentCount": item.get("commentCount", 0),
            },
            "author": {
                "uniqueId": author.get("uniqueId", ""),
                "nickname": author.get("nickname", ""),
            },
        }

    # Format 2: standard TikTok API (keyword_search, aweme_id/statistics/author)
    stats = inner.get("statistics") or {}
    author = inner.get("author") or {}
    aweme_id = inner.get("aweme_id") or inner.get("id") or ""
    create_time = inner.get("create_time") or inner.get("createTime")
    return {
        "id": str(aweme_id),
        "createTime": create_time,
        "desc": inner.get("desc") or inner.get("description") or "",
        "stats": {
            "playCount": stats.get("play_count") or stats.get("playCount") or 0,
            "diggCount": stats.get("digg_count") or stats.get("diggCount") or 0,
            "shareCount": stats.get("share_count") or stats.get("shareCount") or 0,
            "commentCount": stats.get("comment_count")
            or stats.get("commentCount")
            or 0,
        },
        "author": {
            "uniqueId": author.get("unique_id") or author.get("uniqueId") or "",
            "nickname": author.get("nickname") or "",
        },
    }


def fetch_hashtag_posts(hashtag, days=7, max_cursor=None):
    if max_cursor is None:
        max_cursor = DEFAULT_MAX_CURSOR
    client = EDClient(ENSEMBLEDATA_API_TOKEN)
    result = client.tiktok.full_hashtag_search(
        hashtag=hashtag,
        days=days,
        max_cursor=max_cursor,
    )
    data = result.data
    if not data:
        return [], []
    raw_posts = (
        data if isinstance(data, list) else data.get("posts", data.get("data", []))
    )
    posts = [_normalize_post(p) for p in raw_posts]
    return posts, posts


def bucket_posts_by_date(posts):
    by_date = defaultdict(list)
    for post in posts:
        create_time = post.get("createTime") or post.get("create_time")
        if not create_time:
            continue
        try:
            ts = int(create_time)
            dt = datetime.fromtimestamp(ts, tz=timezone.utc).date()
        except (ValueError, TypeError, OSError):
            try:
                dt = datetime.fromisoformat(str(create_time)).date()
            except ValueError:
                continue
        by_date[dt].append(post)
    return dict(by_date)


def aggregate_posts_by_date(posts):
    by_date = bucket_posts_by_date(posts)

    daily_stats = {}
    for dt, day_posts in sorted(by_date.items()):
        creators = set()
        total_views = 0
        total_likes = 0
        total_shares = 0
        total_comments = 0
        for p in day_posts:
            stats = p.get("stats") or p.get("statistics") or {}
            views = (
                stats.get("playCount")
                or stats.get("play_count")
                or stats.get("views", 0)
            )
            likes = (
                stats.get("diggCount")
                or stats.get("digg_count")
                or stats.get("likes", 0)
            )
            shares = (
                stats.get("shareCount")
                or stats.get("share_count")
                or stats.get("shares", 0)
            )
            comments = (
                stats.get("commentCount")
                or stats.get("comment_count")
                or stats.get("comments", 0)
            )
            total_views += int(views or 0)
            total_likes += int(likes or 0)
            total_shares += int(shares or 0)
            total_comments += int(comments or 0)

            author = p.get("author") or {}
            author_id = (
                author.get("uniqueId")
                or author.get("unique_id")
                or p.get("author_id", "")
            )
            if author_id:
                creators.add(author_id)

        count = len(day_posts)
        daily_stats[dt] = {
            "post_count": count,
            "total_views": total_views,
            "total_likes": total_likes,
            "total_shares": total_shares,
            "total_comments": total_comments,
            "unique_creators": len(creators),
            "avg_views": total_views / count if count else 0,
            "avg_likes": total_likes / count if count else 0,
        }
    return daily_stats


def get_top_posts(posts, n=5):
    scored = []
    for p in posts:
        stats = p.get("stats") or p.get("statistics") or {}
        views = int(
            stats.get("playCount")
            or stats.get("play_count")
            or stats.get("views", 0)
            or 0
        )
        likes = int(
            stats.get("diggCount")
            or stats.get("digg_count")
            or stats.get("likes", 0)
            or 0
        )
        author = p.get("author") or {}
        author_name = author.get("uniqueId") or author.get("unique_id") or ""
        desc = p.get("desc") or p.get("description") or ""
        post_id = p.get("id") or p.get("video_id") or ""
        scored.append(
            {
                "id": str(post_id),
                "author": author_name,
                "desc": desc[:200],
                "views": views,
                "likes": likes,
            }
        )
    scored.sort(key=lambda x: x["views"], reverse=True)
    return scored[:n]


_RELEVANCE_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "have",
        "been",
        "are",
        "was",
        "were",
        "will",
        "can",
        "its",
        "not",
        "but",
        "all",
        "one",
        "our",
        "her",
        "his",
        "she",
        "him",
        "they",
        "them",
        "who",
        "how",
        "what",
        "when",
        "where",
        "which",
        "about",
        "into",
        "over",
        "after",
        "before",
        "book",
        "novel",
    }
)
_TOKENIZE_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text):
    return [
        w
        for w in _TOKENIZE_RE.findall(text.lower())
        if len(w) >= 3 and w not in _RELEVANCE_STOPWORDS
    ]


def _post_match_text(post):
    desc = (post.get("desc") or post.get("description") or "").strip()
    author = post.get("author")
    if isinstance(author, dict):
        author_text = (
            author.get("nickname")
            or author.get("uniqueId")
            or author.get("unique_id")
            or ""
        )
    elif isinstance(author, str):
        author_text = author
    else:
        author_text = post.get("author_id") or post.get("author_name") or ""
    return f"{desc} {author_text}".strip() if author_text else desc


def filter_relevant_posts(posts, title, author=None):
    if not posts:
        return []

    strict_matches = []
    is_generic_title = False
    try:
        from engine.corroboration import _is_generic_title, _social_match_signal

        is_generic_title = bool(_is_generic_title(title))
        for post in posts:
            signal = _social_match_signal(title, author, _post_match_text(post))
            if signal["is_match"]:
                strict_matches.append(post)
    except Exception:
        logger.warning(
            "Strict TikTok relevance matching failed for title=%r author=%r",
            title,
            author,
            exc_info=True,
        )
        strict_matches = []

    if strict_matches or is_generic_title:
        return strict_matches

    title_words = _tokenize(title)
    author_words = _tokenize(author) if author else []
    all_words = title_words + author_words
    if not all_words:
        return posts

    patterns = [re.compile(r"\b" + re.escape(w) + r"\b") for w in all_words]
    threshold = max(2, len(title_words)) if len(title_words) > 1 else 1

    relevant = []
    for p in posts:
        desc = _post_match_text(p).lower()
        matches = sum(1 for pat in patterns if pat.search(desc))
        if matches >= threshold:
            relevant.append(p)
    return relevant


_POST_UPSERT_SQL = """
    INSERT INTO tiktok_post
        (tiktok_id, group_id, hashtag, author_id, author_name, description,
         play_count, digg_count, share_count, comment_count,
         created_at_ts, post_date, snapshot_date)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (tiktok_id, group_id) DO UPDATE SET
        play_count    = GREATEST(tiktok_post.play_count, EXCLUDED.play_count),
        digg_count    = GREATEST(tiktok_post.digg_count, EXCLUDED.digg_count),
        share_count   = GREATEST(tiktok_post.share_count, EXCLUDED.share_count),
        comment_count = GREATEST(tiktok_post.comment_count, EXCLUDED.comment_count),
        snapshot_date = EXCLUDED.snapshot_date,
        captured_at   = NOW()
"""


def _upsert_posts(
    group_id, hashtag, posts, snapshot_date, limit=TIKTOK_STORED_POSTS_LIMIT
):
    scored = []
    for p in posts:
        stats = p.get("stats") or p.get("statistics") or {}
        views = int(
            stats.get("playCount")
            or stats.get("play_count")
            or stats.get("views", 0)
            or 0
        )
        scored.append((views, p))
    scored.sort(key=lambda x: x[0], reverse=True)

    batch_params = []
    for _, p in scored[:limit]:
        post_id = p.get("id") or p.get("video_id") or ""
        if not post_id:
            continue
        stats = p.get("stats") or p.get("statistics") or {}
        author = p.get("author") or {}
        author_id = author.get("uniqueId") or author.get("unique_id") or ""
        author_name = (
            author.get("nickname")
            or author.get("uniqueId")
            or author.get("unique_id")
            or ""
        )
        desc = p.get("desc") or p.get("description") or ""
        play = int(
            stats.get("playCount")
            or stats.get("play_count")
            or stats.get("views", 0)
            or 0
        )
        digg = int(
            stats.get("diggCount")
            or stats.get("digg_count")
            or stats.get("likes", 0)
            or 0
        )
        share = int(
            stats.get("shareCount")
            or stats.get("share_count")
            or stats.get("shares", 0)
            or 0
        )
        comment = int(
            stats.get("commentCount")
            or stats.get("comment_count")
            or stats.get("comments", 0)
            or 0
        )

        create_time = p.get("createTime") or p.get("create_time")
        created_ts = None
        post_date = None
        if create_time:
            try:
                ts = int(create_time)
                created_ts = ts
                post_date = datetime.fromtimestamp(ts, tz=timezone.utc).date()
            except (ValueError, TypeError, OSError):
                pass

        batch_params.append(
            (
                str(post_id),
                group_id,
                hashtag,
                author_id,
                author_name,
                desc[:500],
                play,
                digg,
                share,
                comment,
                created_ts,
                post_date,
                snapshot_date,
            )
        )

    if batch_params:
        execute_batch(_POST_UPSERT_SQL, batch_params)


def _run_book_extraction(group_id: int, posts: list[dict]):
    try:
        from engine.book_extractor import extract_books_from_posts, upsert_book_mentions

        extractions = extract_books_from_posts(posts)
        if extractions:
            upsert_book_mentions(group_id, extractions, posts)
    except Exception as e:
        logger.error("Book extraction failed for group_id=%d: %s", group_id, e)


def _fetch_daily_comments(group_id, posts_per_group=None):
    from engine.comment_analyzer import analyze_comments, save_comment_signal

    if posts_per_group is None:
        posts_per_group = TIKTOK_COMMENT_POSTS_PER_GROUP

    # Prioritize recent posts (last 30 days) with high views that haven't been analyzed yet
    rows = execute_query(
        """
        SELECT p.id, p.tiktok_id, p.book_title
        FROM tiktok_post p
        LEFT JOIN tiktok_comment_signal cs ON cs.post_id = p.id
        WHERE p.group_id = %s
          AND p.book_title IS NOT NULL
          AND cs.post_id IS NULL
          AND p.post_date >= CURRENT_DATE - 30
        ORDER BY p.play_count DESC
        LIMIT %s
        """,
        [group_id, posts_per_group],
    )
    if not rows:
        return

    for row in rows:
        comments = fetch_post_comments(
            row["tiktok_id"], max_comments=TIKTOK_COMMENT_MAX_PER_POST
        )
        if not comments:
            continue
        analysis = analyze_comments(comments)
        save_comment_signal(row["id"], analysis)
        logger.info(
            "  comments for post %s: %d analyzed, buzz=%s%%",
            row["tiktok_id"],
            analysis["total_comments_analyzed"],
            analysis["adaptation_buzz_score"],
        )
        time.sleep(1)


class TikTokSource(BaseSource):
    def __init__(self, skip_extraction: bool = False):
        self.skip_extraction = skip_extraction

    def discover(self) -> list[DiscoveryResult]:
        groups = _get_tracked_groups()
        today = date.today()
        results = []

        for group in groups:
            if _already_fetched_today(
                group["id"], today, expected_hashtags=group["hashtags"]
            ):
                logger.info("Group '%s' already fetched today, skipping", group["name"])
                continue

            all_posts = []
            seen_keys = set()
            for hashtag in group["hashtags"]:
                logger.info(
                    "Fetching hashtag #%s for group '%s'", hashtag, group["name"]
                )
                try:
                    posts, _ = fetch_hashtag_posts(hashtag, days=7)
                except Exception as e:
                    logger.error("Failed to fetch #%s: %s", hashtag, e)
                    continue

                deduped = []
                for p in posts:
                    author = p.get("author") or {}
                    author_id = author.get("uniqueId") or author.get("unique_id") or ""
                    create_time = p.get("createTime") or p.get("create_time") or ""
                    key = f"{author_id}:{create_time}"
                    if key not in seen_keys:
                        seen_keys.add(key)
                        deduped.append(p)

                daily = aggregate_posts_by_date(deduped)
                for dt, stats in daily.items():
                    _upsert_daily(group["id"], hashtag, stats, dt)

                _upsert_posts(group["id"], hashtag, deduped, today)
                all_posts.extend(deduped)
                logger.info(
                    "  #%s: %d posts, %d daily buckets",
                    hashtag,
                    len(deduped),
                    len(daily),
                )
                _ed_sleep(1.0)

            total_posts = len(all_posts)
            if total_posts > 0:
                if not self.skip_extraction:
                    _run_book_extraction(group["id"], all_posts)

                try:
                    _fetch_daily_comments(group["id"])
                except Exception as e:
                    logger.error(
                        "Comment fetch failed for group %d: %s", group["id"], e
                    )

                results.append(
                    DiscoveryResult(
                        source="tiktok",
                        raw_title=group["name"],
                        confidence=0.5,
                        growth_indicator=None,
                        category_context="tiktok_hashtag_group",
                        metadata={"group_id": group["id"], "post_count": total_posts},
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
                    author_rows = execute_query(
                        """
                        SELECT MAX(book_author) AS book_author
                        FROM tiktok_book_mention
                        WHERE topic_id = %s
                          AND book_author IS NOT NULL
                          AND book_author != ''
                        """,
                        [topic_id],
                    )
                    keyword_author = (
                        author_rows[0].get("book_author") if author_rows else None
                    )
                    logger.info(
                        "Keyword search '%s' for topic_id=%d", keyword, topic_id
                    )
                    try:
                        kw_posts = fetch_keyword_posts(keyword, period="7")
                        relevant = filter_relevant_posts(
                            kw_posts, keyword, keyword_author
                        )
                        kw_by_date = bucket_posts_by_date(relevant)
                        kw_daily = aggregate_posts_by_date(relevant)
                        for dt, stats in kw_daily.items():
                            day_top = get_top_posts(kw_by_date.get(dt, []), n=3)
                            _upsert_keyword_daily(
                                topic_id, keyword, stats, dt, top_posts=day_top
                            )
                        logger.info(
                            "  keyword '%s': %d posts, %d daily buckets",
                            keyword,
                            len(relevant),
                            len(kw_daily),
                        )
                    except Exception as e:
                        logger.error("Keyword search failed for '%s': %s", keyword, e)
                    _ed_sleep(1.0)

        return results

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        rows = execute_query(
            """
            SELECT thg.id, thg.name, thg.hashtags
            FROM tiktok_hashtag_group thg
            WHERE thg.topic_id = %s AND thg.tracked = TRUE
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
                SELECT SUM(post_count) as posts,
                       AVG(avg_views) as avg_views,
                       AVG(avg_likes) as avg_likes,
                       SUM(unique_creators) as creators
                FROM tiktok_hashtag_daily
                WHERE group_id = %s AND snapshot_date = %s
                """,
                (group["id"], today),
            )
            if not agg or not agg[0]["posts"]:
                continue

            row = agg[0]
            metrics = [
                ("posts_per_day", float(row["posts"] or 0)),
                ("avg_views", float(row["avg_views"] or 0)),
                ("avg_likes", float(row["avg_likes"] or 0)),
                ("unique_creators", float(row["creators"] or 0)),
            ]
            for metric_name, value in metrics:
                mr = MetricResult(
                    source="tiktok",
                    topic_id=topic_id,
                    metric_name=metric_name,
                    metric_value=value,
                    metadata={"group_id": group["id"], "group_name": group["name"]},
                    snapshot_date=today,
                )
                results.append(mr)

        return results

    def health_check(self) -> dict:
        status = {
            "source": "tiktok",
            "healthy": False,
            "checked_at": date.today().isoformat(),
        }
        if not ENSEMBLEDATA_API_TOKEN:
            status["error"] = "ENSEMBLEDATA_API_TOKEN not set"
            return status
        try:
            client = EDClient(ENSEMBLEDATA_API_TOKEN)
            result = client.tiktok.hashtag_search(hashtag="booktok")
            if result.data:
                status["healthy"] = True
            else:
                status["error"] = "Empty response"
        except Exception as e:
            status["error"] = str(e)
        return status
