import argparse
import json
import logging
import re
from pathlib import Path

import yaml

from db.connection import execute_query, execute_write

logger = logging.getLogger(__name__)

YAML_PATH = Path(__file__).resolve().parents[1] / "config" / "topics.yaml"

SOURCES_ORDER = [
    "wikipedia",
    "ao3",
    "goodreads",
    "tumblr",
    "keepa",
]
REMOVED_SOURCES = {"youtube"}


def slugify(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def load_yaml():
    with open(YAML_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def save_yaml(data):
    YAML_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(YAML_PATH, "w", encoding="utf-8") as f:
        yaml.dump(
            data,
            f,
            default_flow_style=False,
            allow_unicode=True,
            sort_keys=False,
            width=120,
        )


def export_from_db():
    topics = execute_query(
        "SELECT id, slug, display_name, aliases, category, subcategory, source_config "
        "FROM topic WHERE status = 'active' ORDER BY id"
    )

    kindle_rows = execute_query(
        "SELECT amazon_node_id, topic_id FROM kindle_category WHERE topic_id IS NOT NULL"
    )
    kindle_by_topic = {}
    for r in kindle_rows:
        kindle_by_topic.setdefault(r["topic_id"], []).append(str(r["amazon_node_id"]))

    reddit_rows = execute_query(
        "SELECT subreddit, topic_id FROM reddit_community WHERE topic_id IS NOT NULL"
    )
    reddit_by_topic = {}
    for r in reddit_rows:
        reddit_by_topic.setdefault(r["topic_id"], []).append(r["subreddit"])

    data = {}
    for t in topics:
        slug = t["slug"] or slugify(t["display_name"])
        entry = {
            "topic_id": t["id"],
            "display_name": t["display_name"],
        }
        if t.get("category"):
            entry["category"] = t["category"]
        if t.get("subcategory"):
            entry["subcategory"] = t["subcategory"]
        if t.get("aliases"):
            entry["aliases"] = list(t["aliases"])

        sc = t.get("source_config") or {}
        if isinstance(sc, str):
            sc = json.loads(sc)
        if sc:
            entry["sources"] = {}
            for src in SOURCES_ORDER:
                if src in sc:
                    entry["sources"][src] = sc[src]
            for src in sorted(set(sc.keys()) - set(SOURCES_ORDER) - REMOVED_SOURCES):
                entry["sources"][src] = sc[src]

        if t["id"] in kindle_by_topic:
            entry["kindle_categories"] = sorted(kindle_by_topic[t["id"]])
        if t["id"] in reddit_by_topic:
            entry["reddit_communities"] = sorted(reddit_by_topic[t["id"]])

        data[slug] = entry

    save_yaml(data)
    logger.info("Exported %d topics to %s", len(data), YAML_PATH)
    return data


def sync_to_db(dry_run=False):
    data = load_yaml()
    logger.info("Loaded %d topics from %s", len(data), YAML_PATH)

    for slug, entry in data.items():
        topic_id = entry["topic_id"]
        display_name = entry["display_name"]
        aliases = entry.get("aliases")
        category = entry.get("category")
        subcategory = entry.get("subcategory")
        sources = entry.get("sources", {})

        existing = execute_query(
            "SELECT id, slug FROM topic WHERE id = %s", (topic_id,)
        )
        if not existing:
            logger.warning(
                "Topic %d (%s) not found in DB, skipping", topic_id, display_name
            )
            continue

        if dry_run:
            logger.info(
                "[DRY RUN] Would update topic %d (%s): slug=%s, %d sources",
                topic_id,
                display_name,
                slug,
                len(sources),
            )
        else:
            execute_write(
                "UPDATE topic SET slug = %s, display_name = %s, aliases = %s, "
                "category = %s, subcategory = %s, source_config = %s::jsonb, "
                "updated_at = NOW() WHERE id = %s",
                (
                    slug,
                    display_name,
                    aliases,
                    category,
                    subcategory,
                    json.dumps(sources) if sources else "{}",
                    topic_id,
                ),
            )
            logger.info(
                "Updated topic %d (%s): %d sources",
                topic_id,
                display_name,
                len(sources),
            )

        kindle_cats = entry.get("kindle_categories", [])
        for node_id in kindle_cats:
            if dry_run:
                logger.info(
                    "[DRY RUN] Would link kindle_category %s -> topic %d",
                    node_id,
                    topic_id,
                )
            else:
                execute_write(
                    "UPDATE kindle_category SET topic_id = %s "
                    "WHERE amazon_node_id = %s AND (topic_id IS NULL OR topic_id = %s)",
                    (topic_id, node_id, topic_id),
                )

        reddit_subs = entry.get("reddit_communities", [])
        for sub in reddit_subs:
            if dry_run:
                logger.info(
                    "[DRY RUN] Would link reddit_community %s -> topic %d",
                    sub,
                    topic_id,
                )
            else:
                execute_write(
                    "UPDATE reddit_community SET topic_id = %s "
                    "WHERE subreddit = %s AND (topic_id IS NULL OR topic_id = %s)",
                    (topic_id, sub, topic_id),
                )

    logger.info("Sync complete%s.", " (dry run)" if dry_run else "")


def sync_single_topic(slug, entry, dry_run=False):
    topic_id = entry["topic_id"]
    display_name = entry["display_name"]
    aliases = entry.get("aliases")
    category = entry.get("category")
    subcategory = entry.get("subcategory")
    sources = entry.get("sources", {})

    if dry_run:
        logger.info("[DRY RUN] Would update topic %d (%s)", topic_id, display_name)
        return

    execute_write(
        "UPDATE topic SET slug = %s, display_name = %s, aliases = %s, "
        "category = %s, subcategory = %s, source_config = %s::jsonb, "
        "updated_at = NOW() WHERE id = %s",
        (
            slug,
            display_name,
            aliases,
            category,
            subcategory,
            json.dumps(sources) if sources else "{}",
            topic_id,
        ),
    )

    for node_id in entry.get("kindle_categories", []):
        execute_write(
            "UPDATE kindle_category SET topic_id = %s "
            "WHERE amazon_node_id = %s AND (topic_id IS NULL OR topic_id = %s)",
            (topic_id, node_id, topic_id),
        )

    for sub in entry.get("reddit_communities", []):
        execute_write(
            "UPDATE reddit_community SET topic_id = %s WHERE subreddit = %s AND (topic_id IS NULL OR topic_id = %s)",
            (topic_id, sub, topic_id),
        )

    logger.info(
        "Synced topic %d (%s): %d sources", topic_id, display_name, len(sources)
    )


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Sync topic config between YAML and DB"
    )
    parser.add_argument("--export", action="store_true", help="Export DB state to YAML")
    parser.add_argument(
        "--dry-run", action="store_true", help="Preview changes without writing"
    )
    args = parser.parse_args()

    if args.export:
        export_from_db()
    else:
        sync_to_db(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
