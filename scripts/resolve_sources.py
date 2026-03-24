import argparse
import json
import logging
import re
import time

import requests

from config.settings import (
    ENSEMBLEDATA_API_TOKEN,
    LLM_MODEL,
    OPENROUTER_API_KEY,
    TUMBLR_API_KEY,
)
from db.connection import execute_query, execute_write

logger = logging.getLogger(__name__)

WIKI_SUMMARY_URL = "https://en.wikipedia.org/api/rest_v1/page/summary/{title}"
AO3_SEARCH_URL = "https://archiveofourown.org/works/search"
GOODREADS_SEARCH_URL = "https://www.goodreads.com/search"
TUMBLR_TAGGED_URL = "https://api.tumblr.com/v2/tagged"

COUNT_PATTERN = re.compile(r"([\d,]+)\s+Found")
GR_BOOK_ID_PATTERN = re.compile(r"/book/show/(\d+)")

SYSTEM_PROMPT = """\
You resolve source-specific identifiers for book/IP topics so they can be \
tracked across platforms. Return JSON only, no markdown fences.

For each source, follow these rules:
- reddit: Provide two lists of subreddits:
  - "dedicated": Subreddits specifically about this topic/fandom (e.g. r/acotar, r/fourthwing, r/EmpyreanSeries). These are subs where every post is about the topic. Include alternate names (series name, fandom name, TV adaptation sub). List 1-5 subs.
  - "broader": Larger subreddits where this topic is frequently discussed but not the sole focus (e.g. r/RomanceBooks, r/Fantasy, r/books, r/television, r/netflix). Pick subs where fans of this genre/medium actually congregate. List 2-6 subs.
  - "keywords": Search terms to find mentions of this topic in broader subs. Include title, author name, abbreviations, and common misspellings. List 2-5 keywords.
  Subreddit names should NOT include the "r/" prefix.
- wikipedia: Article titles must be exact Wikipedia article names. Include disambiguation variants (e.g. both "Title" and "Title (novel)" or "Title (TV series)"). If the specific work may not have its own Wikipedia article (e.g. lesser-known books), also include the author's article as a fallback (e.g. "Rachel Reid (author)"). Separate articles into two lists: "articles" for the work itself and "author_articles" for author pages. Author pages are noisier (they spike for any of the author's works) but useful when the work has no dedicated article. List 1-3 work articles and 0-1 author articles.
- ao3: Tags use AO3's canonical fandom tag format: "Series Name - Author Name" for books, "Title (TV)" for shows. List 1-3 tags.
- goodreads: Provide the most representative single book. Include book_id if you know it, otherwise just title and author.
- tumblr: Lowercase tags people actually use on Tumblr. Include abbreviations and variants. List 1-4 tags.
- youtube: A search query string that finds relevant YouTube videos about this topic.
- keepa: Only include if you know specific Kindle ASINs. Usually omit this.
- bluesky: Search keywords people use when posting about this topic on Bluesky. Include title, author, abbreviations. List 2-4 keywords.
- threads: Search keywords people use when posting about this topic on Threads. Include title, author, abbreviations. List 2-4 keywords.
- tiktok: Keywords people search for on TikTok about this topic. The FIRST keyword must be highly specific to this work (e.g. "title + author last name" or a unique hashtag like #fourthwing). Generic phrases that could match unrelated content (e.g. "thriller booktok", "domestic thriller") should NOT be included -- only terms specific enough that most results will be about this work. List 1-4 keywords.
- openlibrary: The canonical book title and author name as they appear on Open Library. Include work_key if you know it (e.g. "/works/OL...").

For ao3, tumblr, youtube, bluesky, threads, and tiktok, include start_year (year the source material was first published/released).

Return format:
{
  "reddit": {"dedicated": ["..."], "broader": ["..."], "keywords": ["..."]},
  "wikipedia": {"articles": ["..."], "author_articles": ["..."]},
  "ao3": {"tags": ["..."], "start_year": YYYY},
  "goodreads": {"book_id": "...", "title": "...", "author": "..."},
  "tumblr": {"tags": ["..."], "start_year": YYYY},
  "youtube": {"q": "...", "start_year": YYYY},
  "bluesky": {"keywords": ["..."], "start_year": YYYY},
  "threads": {"keywords": ["..."], "start_year": YYYY},
  "tiktok": {"keywords": ["..."], "start_year": YYYY},
  "openlibrary": {"title": "...", "author": "...", "work_key": "/works/OL..."}
}

Omit any source you cannot provide good identifiers for."""


def get_topic(topic_id):
    rows = execute_query(
        "SELECT id, display_name, aliases, category, subcategory, description FROM topic WHERE id = %s",
        (topic_id,),
    )
    if not rows:
        return None
    return dict(rows[0])


def get_existing_config(topic_id):
    rows = execute_query(
        "SELECT source_config FROM topic WHERE id = %s",
        (topic_id,),
    )
    if rows and rows[0]["source_config"]:
        return rows[0]["source_config"]
    return {}


def call_claude(topic):
    from openai import OpenAI

    client = OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=OPENROUTER_API_KEY,
    )

    aliases = topic.get("aliases") or []
    user_msg = (
        f"Topic: {topic['display_name']}\n"
        f"Category: {topic.get('category', 'unknown')}\n"
        f"Subcategory: {topic.get('subcategory', '')}\n"
        f"Aliases: {', '.join(aliases) if aliases else 'none'}\n"
        f"Description: {topic.get('description', '') or ''}\n"
    )

    logger.info("Calling Claude to propose source identifiers...")
    response = client.chat.completions.create(
        model=LLM_MODEL,
        max_tokens=1024,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_msg},
        ],
    )

    text = response.choices[0].message.content.strip()
    logger.info("Raw Claude response (%d chars): %s", len(text), text[:200])
    # Strip markdown fences if present
    if "```" in text:
        match = re.search(r"```(?:json)?\s*\n?(.*?)\n?\s*```", text, re.DOTALL)
        if match:
            text = match.group(1).strip()
    # Try to find JSON object if there's surrounding text
    if not text.startswith("{"):
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            text = match.group(0)
        else:
            logger.warning(
                "LLM returned no JSON for topic — likely could not identify it. "
                "Response: %s",
                text[:300],
            )
            return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        logger.warning("LLM returned malformed JSON: %s", text[:300])
        return {}


def _check_wikipedia_article(title):
    encoded = title.replace(" ", "_")
    try:
        resp = requests.get(
            WIKI_SUMMARY_URL.format(title=encoded),
            headers={"User-Agent": "audience-intelligence/1.0"},
            timeout=10,
        )
        if resp.status_code == 200:
            return True
        logger.warning("  Wikipedia NOT FOUND: %s (HTTP %d)", title, resp.status_code)
    except Exception as e:
        logger.warning("  Wikipedia ERROR: %s (%s)", title, e)
    return False


def validate_wikipedia(config):
    validated = []
    for title in config.get("articles", []):
        if _check_wikipedia_article(title):
            logger.info("  Wikipedia OK: %s", title)
            validated.append(title)
        time.sleep(0.3)

    validated_author = []
    for title in config.get("author_articles", []):
        if _check_wikipedia_article(title):
            logger.info("  Wikipedia OK (author): %s", title)
            validated_author.append(title)
        time.sleep(0.3)

    if not validated and not validated_author:
        return None
    result = {}
    if validated:
        result["articles"] = validated
    if validated_author:
        result["author_articles"] = validated_author
    return result


def validate_ao3(config):
    validated = []
    session = requests.Session()
    session.cookies.set("view_adult", "true", domain="archiveofourown.org")

    for tag in config.get("tags", []):
        try:
            resp = session.get(
                AO3_SEARCH_URL,
                params={"work_search[fandom_names]": tag, "commit": "Search"},
                headers={"User-Agent": "audience-intelligence/1.0"},
                timeout=30,
            )
            if resp.status_code == 200:
                match = COUNT_PATTERN.search(resp.text)
                if match:
                    count = int(match.group(1).replace(",", ""))
                    logger.info("  AO3 OK: %s (%d works)", tag, count)
                    validated.append(tag)
                elif "No results found" in resp.text or "0 Found" in resp.text:
                    logger.warning("  AO3 EMPTY: %s (0 works)", tag)
                else:
                    logger.warning("  AO3 UNKNOWN: %s (could not parse count)", tag)
            else:
                logger.warning("  AO3 ERROR: %s (HTTP %d)", tag, resp.status_code)
        except Exception as e:
            logger.warning("  AO3 ERROR: %s (%s)", tag, e)
        time.sleep(5)

    if validated:
        result = {"tags": validated}
        if config.get("start_year"):
            result["start_year"] = config["start_year"]
        return result
    return None


def validate_goodreads(config):
    book_id = config.get("book_id")
    title = config.get("title", "")
    author = config.get("author", "")

    if book_id:
        try:
            resp = requests.get(
                f"https://www.goodreads.com/book/show/{book_id}",
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=15,
            )
            if resp.status_code == 200:
                logger.info("  Goodreads OK: book_id=%s", book_id)
                result = {"book_id": book_id, "title": title}
                return result
        except Exception as e:
            logger.warning("  Goodreads ERROR checking book_id %s: %s", book_id, e)

    # Try searching
    query = f"{title} {author}".strip()
    if not query:
        return None
    try:
        resp = requests.get(
            GOODREADS_SEARCH_URL,
            params={"q": query},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=15,
        )
        if resp.status_code == 200:
            match = GR_BOOK_ID_PATTERN.search(resp.text)
            if match:
                found_id = match.group(1)
                logger.info(
                    "  Goodreads OK: searched '%s', found book_id=%s", query, found_id
                )
                return {"book_id": found_id, "title": title}
            logger.warning(
                "  Goodreads: no book_id found in search results for '%s'", query
            )
        else:
            logger.warning(
                "  Goodreads ERROR: HTTP %d for search '%s'", resp.status_code, query
            )
    except Exception as e:
        logger.warning("  Goodreads ERROR: %s", e)

    return None


def validate_tumblr(config):
    if not TUMBLR_API_KEY:
        logger.info("  Tumblr: TUMBLR_API_KEY not set, skipping validation")
        return config

    validated = []
    for tag in config.get("tags", []):
        try:
            resp = requests.get(
                TUMBLR_TAGGED_URL,
                params={"tag": tag, "api_key": TUMBLR_API_KEY, "limit": 1},
                timeout=10,
            )
            if resp.status_code == 200:
                posts = resp.json().get("response", [])
                if posts:
                    logger.info("  Tumblr OK: '%s' (posts exist)", tag)
                    validated.append(tag)
                else:
                    logger.warning("  Tumblr EMPTY: '%s' (no posts)", tag)
            else:
                logger.warning("  Tumblr ERROR: '%s' (HTTP %d)", tag, resp.status_code)
        except Exception as e:
            logger.warning("  Tumblr ERROR: '%s' (%s)", tag, e)
        time.sleep(1)

    if validated:
        result = {"tags": validated}
        if config.get("start_year"):
            result["start_year"] = config["start_year"]
        return result
    return None


BLUESKY_SEARCH_URL = "https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts"
OPENLIBRARY_SEARCH_URL = "https://openlibrary.org/search.json"


def validate_bluesky(config):
    validated = []
    for keyword in config.get("keywords", []):
        try:
            resp = requests.get(
                BLUESKY_SEARCH_URL,
                params={"q": keyword, "limit": 5},
                timeout=15,
            )
            if resp.status_code == 200:
                posts = resp.json().get("posts", [])
                if posts:
                    logger.info(
                        "  Bluesky OK: '%s' (%d posts found)", keyword, len(posts)
                    )
                    validated.append(keyword)
                else:
                    logger.warning("  Bluesky EMPTY: '%s' (no posts)", keyword)
            else:
                logger.warning(
                    "  Bluesky ERROR: '%s' (HTTP %d)", keyword, resp.status_code
                )
        except Exception as e:
            logger.warning("  Bluesky ERROR: '%s' (%s)", keyword, e)
        time.sleep(1)

    if validated:
        result = {"keywords": validated}
        if config.get("start_year"):
            result["start_year"] = config["start_year"]
        return result
    return None


def validate_threads(config):
    if not ENSEMBLEDATA_API_TOKEN:
        logger.info("  Threads: ENSEMBLEDATA_API_TOKEN not set, skipping validation")
        return config

    from sources.threads import search_keyword

    validated = []
    for keyword in config.get("keywords", []):
        try:
            posts = search_keyword(keyword)
            if posts:
                logger.info("  Threads OK: '%s' (%d posts found)", keyword, len(posts))
                validated.append(keyword)
            else:
                logger.warning("  Threads EMPTY: '%s' (no posts)", keyword)
        except Exception as e:
            logger.warning("  Threads ERROR: '%s' (%s)", keyword, e)
        time.sleep(1)

    if validated:
        result = {"keywords": validated}
        if config.get("start_year"):
            result["start_year"] = config["start_year"]
        return result
    return None


def validate_tiktok(config):
    if not ENSEMBLEDATA_API_TOKEN:
        logger.info("  TikTok: ENSEMBLEDATA_API_TOKEN not set, skipping validation")
        return config

    from sources.tiktok import fetch_keyword_posts

    validated = []
    for keyword in config.get("keywords", []):
        try:
            posts = fetch_keyword_posts(keyword, period="7")
            if posts:
                logger.info("  TikTok OK: '%s' (%d posts found)", keyword, len(posts))
                validated.append(keyword)
            else:
                logger.warning("  TikTok EMPTY: '%s' (no posts)", keyword)
        except Exception as e:
            logger.warning("  TikTok ERROR: '%s' (%s)", keyword, e)
        time.sleep(1)

    if validated:
        result = {"keywords": validated}
        if config.get("start_year"):
            result["start_year"] = config["start_year"]
        return result
    return None


def validate_openlibrary(config):
    title = config.get("title", "")
    author = config.get("author", "")
    if not title:
        return None

    try:
        params = {"q": title, "limit": 5, "fields": "key,title,author_name"}
        if author:
            params["author"] = author
        resp = requests.get(OPENLIBRARY_SEARCH_URL, params=params, timeout=15)
        if resp.status_code == 200:
            docs = resp.json().get("docs", [])
            if docs:
                work_key = docs[0].get("key", "")
                found_title = docs[0].get("title", "")
                logger.info(
                    "  Open Library OK: '%s' -> %s (%s)", title, work_key, found_title
                )
                return {"title": title, "author": author, "work_key": work_key}
            logger.warning("  Open Library EMPTY: '%s' (no results)", title)
        else:
            logger.warning(
                "  Open Library ERROR: HTTP %d for '%s'", resp.status_code, title
            )
    except Exception as e:
        logger.warning("  Open Library ERROR: '%s' (%s)", title, e)

    return None


def validate_reddit(config, topic_id):
    session = requests.Session()
    session.headers.update(
        {"User-Agent": "audience-intelligence:v1.0 (trend analysis bot)"}
    )

    validated_dedicated = []
    for sub_name in config.get("dedicated", []):
        try:
            time.sleep(2)
            resp = session.get(
                f"https://www.reddit.com/r/{sub_name}/about.json",
                timeout=15,
            )
            if resp.status_code == 200:
                data = resp.json()
                if data.get("kind") == "t5" and "data" in data:
                    subscribers = data["data"].get("subscribers", 0)
                    logger.info(
                        "  Reddit OK: r/%s (%d subscribers)", sub_name, subscribers
                    )
                    validated_dedicated.append(sub_name)
                    # Create reddit_community row linked to this topic
                    execute_write(
                        """
                        INSERT INTO reddit_community (subreddit, display_name, topic_id, tracked)
                        VALUES (%s, %s, %s, TRUE)
                        ON CONFLICT (subreddit) DO UPDATE SET
                            topic_id = COALESCE(reddit_community.topic_id, EXCLUDED.topic_id),
                            tracked = TRUE
                        """,
                        [
                            sub_name,
                            data["data"].get("display_name", sub_name),
                            topic_id,
                        ],
                    )
                else:
                    logger.warning(
                        "  Reddit NOT FOUND: r/%s (not a subreddit)", sub_name
                    )
            elif resp.status_code == 404:
                logger.warning("  Reddit NOT FOUND: r/%s (404)", sub_name)
            else:
                logger.warning(
                    "  Reddit ERROR: r/%s (HTTP %d)", sub_name, resp.status_code
                )
        except Exception as e:
            logger.warning("  Reddit ERROR: r/%s (%s)", sub_name, e)

    validated_broader = []
    for sub_name in config.get("broader", []):
        try:
            time.sleep(2)
            resp = session.get(
                f"https://www.reddit.com/r/{sub_name}/about.json",
                timeout=15,
            )
            if resp.status_code == 200:
                data = resp.json()
                if data.get("kind") == "t5":
                    subscribers = data["data"].get("subscribers", 0)
                    logger.info(
                        "  Reddit OK: r/%s (%d subscribers, broader)",
                        sub_name,
                        subscribers,
                    )
                    validated_broader.append(sub_name)
            elif resp.status_code == 404:
                logger.warning("  Reddit NOT FOUND: r/%s (404)", sub_name)
            else:
                logger.warning(
                    "  Reddit ERROR: r/%s (HTTP %d)", sub_name, resp.status_code
                )
        except Exception as e:
            logger.warning("  Reddit ERROR: r/%s (%s)", sub_name, e)

    if not validated_dedicated and not validated_broader:
        return None

    result = {}
    if validated_dedicated:
        result["dedicated"] = validated_dedicated
    if validated_broader:
        result["broader"] = validated_broader
    if config.get("keywords"):
        result["keywords"] = config["keywords"]
    return result


def resolve(topic_id, skip_validation=False):
    topic = get_topic(topic_id)
    if not topic:
        logger.error("Topic %d not found", topic_id)
        return None

    existing = get_existing_config(topic_id)
    if existing:
        logger.info(
            "Topic %d already has source_config with %d sources: %s",
            topic_id,
            len(existing),
            list(existing.keys()),
        )
        logger.info(
            "Will merge new results (existing sources preserved unless re-resolved)"
        )

    proposed = call_claude(topic)
    logger.info("Claude proposed %d sources: %s", len(proposed), list(proposed.keys()))
    for source, cfg in proposed.items():
        logger.info("  %s: %s", source, json.dumps(cfg, ensure_ascii=False))

    if skip_validation:
        final = proposed
        logger.info("Skipping validation (--skip-validation)")
    else:
        final = {}
        logger.info("")
        logger.info("Validating proposed identifiers...")

        if "reddit" in proposed:
            result = validate_reddit(proposed["reddit"], topic_id)
            if result:
                final["reddit"] = result

        if "wikipedia" in proposed:
            result = validate_wikipedia(proposed["wikipedia"])
            if result:
                final["wikipedia"] = result

        if "ao3" in proposed:
            result = validate_ao3(proposed["ao3"])
            if result:
                final["ao3"] = result

        if "goodreads" in proposed:
            result = validate_goodreads(proposed["goodreads"])
            if result:
                final["goodreads"] = result

        if "tumblr" in proposed:
            result = validate_tumblr(proposed["tumblr"])
            if result:
                final["tumblr"] = result

        if "youtube" in proposed:
            final["youtube"] = proposed["youtube"]
            logger.info("  YouTube: accepted (no validation needed)")

        if "bluesky" in proposed:
            result = validate_bluesky(proposed["bluesky"])
            if result:
                final["bluesky"] = result

        if "threads" in proposed:
            result = validate_threads(proposed["threads"])
            if result:
                final["threads"] = result

        if "tiktok" in proposed:
            result = validate_tiktok(proposed["tiktok"])
            if result:
                final["tiktok"] = result

        if "openlibrary" in proposed:
            result = validate_openlibrary(proposed["openlibrary"])
            if result:
                final["openlibrary"] = result

        if "keepa" in proposed:
            final["keepa"] = proposed["keepa"]
            logger.info("  Keepa: accepted (manual verification recommended)")

    # Merge with existing config (deep-merge tiktok to preserve group_ids)
    merged = dict(existing) if existing else {}
    for key, val in final.items():
        if key == "tiktok" and key in merged and isinstance(merged[key], dict):
            merged_tiktok = dict(merged[key])
            merged_tiktok.update(val)
            merged[key] = merged_tiktok
        else:
            merged[key] = val

    config_json = json.dumps(merged)
    execute_write(
        "UPDATE topic SET source_config = %s::jsonb, updated_at = NOW() WHERE id = %s",
        (config_json, topic_id),
    )

    logger.info("")
    logger.info("=== Summary for %s (topic %d) ===", topic["display_name"], topic_id)
    for source in [
        "reddit",
        "wikipedia",
        "ao3",
        "goodreads",
        "tumblr",
        "youtube",
        "bluesky",
        "threads",
        "tiktok",
        "openlibrary",
        "keepa",
    ]:
        if source in final:
            logger.info("  %-12s RESOLVED", source)
        elif source in merged:
            logger.info("  %-12s EXISTING", source)
        else:
            logger.info("  %-12s MISSING", source)

    logger.info("Stored %d sources in topic.source_config", len(merged))
    return merged


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Resolve source identifiers for a topic using LLM + validation"
    )
    parser.add_argument("topic_id", type=int, help="Topic ID to resolve")
    parser.add_argument(
        "--skip-validation",
        action="store_true",
        help="Skip API validation of proposed identifiers",
    )
    args = parser.parse_args()

    if not OPENROUTER_API_KEY:
        print("OPENROUTER_API_KEY not set in environment")
        raise SystemExit(1)

    resolve(args.topic_id, skip_validation=args.skip_validation)


if __name__ == "__main__":
    main()
