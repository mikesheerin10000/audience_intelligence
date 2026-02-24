import argparse
import json
import logging
import re
import time

import requests

from config.settings import ANTHROPIC_API_KEY, TUMBLR_API_KEY
from db.connection import execute_query, execute_write

logger = logging.getLogger(__name__)

WIKI_SUMMARY_URL = "https://en.wikipedia.org/api/rest_v1/page/summary/{title}"
AO3_SEARCH_URL = "https://archiveofourown.org/works/search"
GOODREADS_SEARCH_URL = "https://www.goodreads.com/search"
TUMBLR_TAGGED_URL = "https://api.tumblr.com/v2/tagged"

COUNT_PATTERN = re.compile(r'([\d,]+)\s+Found')
GR_BOOK_ID_PATTERN = re.compile(r'/book/show/(\d+)')

SYSTEM_PROMPT = """You resolve source-specific identifiers for book/IP topics so they can be tracked across platforms. Return JSON only, no markdown fences.

For each source, follow these rules:
- wikipedia: Article titles must be exact Wikipedia article names. Include disambiguation variants (e.g. both "Title" and "Title (novel)" or "Title (TV series)"). List 1-3 articles.
- ao3: Tags use AO3's canonical fandom tag format: "Series Name - Author Name" for books, "Title (TV)" for shows. List 1-3 tags.
- goodreads: Provide the most representative single book. Include book_id if you know it, otherwise just title and author.
- tumblr: Lowercase tags people actually use on Tumblr. Include abbreviations and variants. List 1-4 tags.
- youtube: A search query string that finds relevant YouTube videos about this topic.
- keepa: Only include if you know specific Kindle ASINs. Usually omit this.

For ao3, tumblr, and youtube, include start_year (year the source material was first published/released).

Return format:
{
  "wikipedia": {"articles": ["..."]},
  "ao3": {"tags": ["..."], "start_year": YYYY},
  "goodreads": {"book_id": "...", "title": "...", "author": "..."},
  "tumblr": {"tags": ["..."], "start_year": YYYY},
  "youtube": {"q": "...", "start_year": YYYY}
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
    import anthropic
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

    aliases = topic.get("aliases") or []
    user_msg = (
        f"Topic: {topic['display_name']}\n"
        f"Category: {topic.get('category', 'unknown')}\n"
        f"Subcategory: {topic.get('subcategory', '')}\n"
        f"Aliases: {', '.join(aliases) if aliases else 'none'}\n"
        f"Description: {topic.get('description', '') or ''}\n"
    )

    logger.info("Calling Claude to propose source identifiers...")
    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=1024,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_msg}],
    )

    text = response.content[0].text.strip()
    # Strip markdown fences if present
    if text.startswith("```"):
        text = re.sub(r'^```\w*\n?', '', text)
        text = re.sub(r'\n?```$', '', text)
    return json.loads(text)


def validate_wikipedia(config):
    validated = []
    for title in config.get("articles", []):
        encoded = title.replace(" ", "_")
        try:
            resp = requests.get(
                WIKI_SUMMARY_URL.format(title=encoded),
                headers={"User-Agent": "audience-intelligence/1.0"},
                timeout=10,
            )
            if resp.status_code == 200:
                logger.info("  Wikipedia OK: %s", title)
                validated.append(title)
            else:
                logger.warning("  Wikipedia NOT FOUND: %s (HTTP %d)", title, resp.status_code)
        except Exception as e:
            logger.warning("  Wikipedia ERROR: %s (%s)", title, e)
        time.sleep(0.3)

    if validated:
        return {"articles": validated}
    return None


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
                logger.info("  Goodreads OK: searched '%s', found book_id=%s", query, found_id)
                return {"book_id": found_id, "title": title}
            else:
                logger.warning("  Goodreads: no book_id found in search results for '%s'", query)
        else:
            logger.warning("  Goodreads ERROR: HTTP %d for search '%s'", resp.status_code, query)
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


def resolve(topic_id, skip_validation=False):
    topic = get_topic(topic_id)
    if not topic:
        logger.error("Topic %d not found", topic_id)
        return

    existing = get_existing_config(topic_id)
    if existing:
        logger.info("Topic %d already has source_config with %d sources: %s",
                     topic_id, len(existing), list(existing.keys()))
        logger.info("Will merge new results (existing sources preserved unless re-resolved)")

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

        if "keepa" in proposed:
            final["keepa"] = proposed["keepa"]
            logger.info("  Keepa: accepted (manual verification recommended)")

    # Merge with existing config
    merged = dict(existing) if existing else {}
    merged.update(final)

    config_json = json.dumps(merged)
    execute_write(
        "UPDATE topic SET source_config = %s::jsonb, updated_at = NOW() WHERE id = %s",
        (config_json, topic_id),
    )

    logger.info("")
    logger.info("=== Summary for %s (topic %d) ===", topic["display_name"], topic_id)
    for source in ["wikipedia", "ao3", "goodreads", "tumblr", "youtube", "keepa"]:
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

    parser = argparse.ArgumentParser(description="Resolve source identifiers for a topic using LLM + validation")
    parser.add_argument("topic_id", type=int, help="Topic ID to resolve")
    parser.add_argument("--skip-validation", action="store_true", help="Skip API validation of proposed identifiers")
    args = parser.parse_args()

    if not ANTHROPIC_API_KEY:
        print("ANTHROPIC_API_KEY not set in environment")
        raise SystemExit(1)

    resolve(args.topic_id, skip_validation=args.skip_validation)


if __name__ == "__main__":
    main()
