import json
import logging
from datetime import date

from openai import APIError, OpenAI

from config.settings import OPENROUTER_API_KEY
from db.connection import execute_batch, execute_query, execute_write
from engine.topic_resolver import find_matching_topic

logger = logging.getLogger(__name__)

MODEL = "anthropic/claude-sonnet-4"
BATCH_SIZE = 50


def extract_books_from_posts(posts: list[dict]) -> dict[str, dict]:
    if not posts or not OPENROUTER_API_KEY:
        return {}

    client = OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=OPENROUTER_API_KEY,
    )

    results = {}
    for i in range(0, len(posts), BATCH_SIZE):
        batch = posts[i : i + BATCH_SIZE]
        batch_results = _extract_batch(client, batch)
        results.update(batch_results)

    return results


def _extract_batch(client: OpenAI, posts: list[dict]) -> dict[str, dict]:
    numbered = []
    post_ids = []
    for idx, p in enumerate(posts):
        post_id = str(p.get("tiktok_id") or p.get("id") or p.get("video_id") or "")
        desc = p.get("description") or p.get("desc") or ""
        if not post_id or not desc.strip():
            continue
        post_ids.append(post_id)
        numbered.append(f"{idx}. [post_id={post_id}] {desc[:300]}")

    if not numbered:
        return {}

    prompt = f"""Extract book titles from these TikTok BookTok captions. For each post that mentions a specific book, return the book title and author if mentioned. Ignore hashtags that are tropes/genres (e.g. #romantasy, #spicybooktok) -- only extract actual book titles.

Return a JSON array. Each element should be:
{{"post_id": "...", "book_title": "...", "book_author": "..."}}

Only include posts that mention a specific book. If a post doesn't mention a book title, skip it entirely. For book_author, use null if not mentioned.

Normalize book titles to their canonical form (e.g. "ACOTAR" -> "A Court of Thorns and Roses", "FW" -> "Fourth Wing").

Posts:
{chr(10).join(numbered)}

Return ONLY the JSON array, no other text."""

    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
            max_tokens=4096,
        )
        raw = response.choices[0].message.content.strip()
        raw = (
            raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        )
        extractions = json.loads(raw)
    except (APIError, json.JSONDecodeError, Exception) as e:
        logger.error("Book extraction failed: %s", e)
        return {}

    results = {}
    for item in extractions:
        pid = str(item.get("post_id", ""))
        title = (item.get("book_title") or "").strip()
        if pid and title:
            results[pid] = {
                "book_title": title,
                "book_author": (item.get("book_author") or "").strip() or None,
            }

    logger.info("Extracted %d book mentions from %d posts", len(results), len(numbered))
    return results


def upsert_book_mentions(
    group_id: int, extractions: dict[str, dict], posts: list[dict]
):
    if not extractions:
        return

    post_map = {}
    for p in posts:
        pid = str(p.get("tiktok_id") or p.get("id") or p.get("video_id") or "")
        if pid:
            post_map[pid] = p

    book_agg: dict[str, dict] = {}

    post_update_params = []
    for post_id, extraction in extractions.items():
        title = extraction["book_title"]
        author = extraction.get("book_author")

        post_update_params.append((title, author, post_id, group_id))

        post = post_map.get(post_id, {})
        stats = post.get("stats") or post.get("statistics") or {}
        views = int(
            stats.get("playCount")
            or stats.get("play_count")
            or stats.get("views")
            or post.get("play_count")
            or 0
        )

        from datetime import datetime, timezone

        create_time = post.get("createTime") or post.get("create_time")
        post_date = None
        if create_time:
            try:
                post_date = datetime.fromtimestamp(
                    int(create_time), tz=timezone.utc
                ).date()
            except (ValueError, TypeError, OSError):
                pass
        if not post_date:
            post_date = post.get("post_date") or date.today()

        title_lower = title.lower()
        if title_lower not in book_agg:
            book_agg[title_lower] = {
                "book_title": title,
                "book_author": author,
                "post_count": 0,
                "total_views": 0,
                "first_seen": post_date,
                "last_seen": post_date,
            }
        agg = book_agg[title_lower]
        agg["post_count"] += 1
        agg["total_views"] += views
        if author and not agg["book_author"]:
            agg["book_author"] = author
        if isinstance(post_date, date):
            if isinstance(agg["first_seen"], date) and post_date < agg["first_seen"]:
                agg["first_seen"] = post_date
            if isinstance(agg["last_seen"], date) and post_date > agg["last_seen"]:
                agg["last_seen"] = post_date

    if post_update_params:
        execute_batch(
            "UPDATE tiktok_post SET book_title = %s, book_author = %s WHERE tiktok_id = %s AND group_id = %s",
            post_update_params,
        )

    book_titles = [agg["book_title"] for agg in book_agg.values()]
    for title in book_titles:
        agg = book_agg[title.lower()]
        topic_id = find_matching_topic(title)
        true_counts = execute_query(
            """
            SELECT COUNT(*) as post_count,
                   COALESCE(SUM(play_count), 0) as total_views,
                   MIN(post_date) as first_seen,
                   MAX(post_date) as last_seen
            FROM tiktok_post
            WHERE group_id = %s AND book_title = %s
            """,
            (group_id, title),
        )
        if true_counts and true_counts[0]["post_count"]:
            row = true_counts[0]
            execute_write(
                """
                INSERT INTO tiktok_book_mention
                    (group_id, book_title, book_author, first_seen, last_seen, post_count, total_views, topic_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (group_id, book_title) DO UPDATE SET
                    book_author = COALESCE(EXCLUDED.book_author, tiktok_book_mention.book_author),
                    first_seen  = LEAST(tiktok_book_mention.first_seen, EXCLUDED.first_seen),
                    last_seen   = GREATEST(tiktok_book_mention.last_seen, EXCLUDED.last_seen),
                    post_count  = EXCLUDED.post_count,
                    total_views = EXCLUDED.total_views,
                    topic_id    = COALESCE(EXCLUDED.topic_id, tiktok_book_mention.topic_id)
                """,
                (
                    group_id,
                    title,
                    agg["book_author"],
                    row["first_seen"] or agg["first_seen"],
                    row["last_seen"] or agg["last_seen"],
                    int(row["post_count"]),
                    int(row["total_views"]),
                    topic_id,
                ),
            )

    logger.info("Upserted %d book mentions for group_id=%d", len(book_agg), group_id)
