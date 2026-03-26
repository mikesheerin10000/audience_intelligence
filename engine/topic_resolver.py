import logging
import re
import string
from collections import defaultdict
from typing import Optional

from rapidfuzz import fuzz
from rapidfuzz import process as fuzz_process

from db.connection import execute_query, execute_write
from sources.base import DiscoveryResult

logger = logging.getLogger(__name__)

FUZZY_THRESHOLD = 85


def normalize_text(text: str) -> str:
    text = text.lower().strip()
    text = text.translate(str.maketrans("", "", string.punctuation))
    text = re.sub(r"\s+", " ", text)
    return text


def generate_slug(title: str) -> str:
    slug = title.lower().strip()
    slug = re.sub(r"[^\w\s-]", "", slug)
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = re.sub(r"-+", "-", slug)
    slug = slug.strip("-")
    return slug


def _load_all_topics() -> list[dict]:
    rows = execute_query(
        "SELECT id, slug, display_name, aliases, category, status FROM topic"
    )
    return rows


def _build_surface_forms(topics: list[dict]) -> dict[str, int]:
    surface_map = {}
    for t in topics:
        tid = t["id"]
        for raw in [t["slug"], t["display_name"]] + (t["aliases"] or []):
            norm = normalize_text(raw)
            if norm and norm not in surface_map:
                surface_map[norm] = tid
    return surface_map


def find_matching_topic(raw_title: str) -> Optional[int]:
    normalized = normalize_text(raw_title)
    if not normalized:
        return None

    topics = _load_all_topics()
    if not topics:
        return None

    surface_map = _build_surface_forms(topics)

    if normalized in surface_map:
        logger.debug(
            "Exact match for '%s' -> topic_id=%d", raw_title, surface_map[normalized]
        )
        return surface_map[normalized]

    slug_form = generate_slug(raw_title)
    for t in topics:
        if t["slug"] == slug_form:
            logger.debug("Slug match for '%s' -> topic_id=%d", raw_title, t["id"])
            return t["id"]

    choices = list(surface_map.keys())
    if not choices:
        return None

    result = fuzz_process.extractOne(
        normalized, choices, scorer=fuzz.token_sort_ratio, score_cutoff=FUZZY_THRESHOLD
    )
    if result:
        match_text, score, _ = result
        topic_id = surface_map[match_text]
        logger.info(
            "Fuzzy match for '%s' -> '%s' (score=%.1f) -> topic_id=%d",
            raw_title,
            match_text,
            score,
            topic_id,
        )
        return topic_id

    logger.debug("No match found for '%s'", raw_title)
    return None


def create_topic(
    title: str,
    category: Optional[str] = None,
    source: Optional[str] = None,
    *,
    return_meta: bool = False,
) -> int | tuple[int, bool]:
    slug = generate_slug(title)
    display_name = title.strip()
    normalized = normalize_text(title)

    aliases = []
    if normalized != slug and normalized != normalize_text(display_name):
        aliases.append(normalized)

    existing = execute_query("SELECT id FROM topic WHERE slug = %s", (slug,))
    if existing:
        topic_id = existing[0]["id"]
        logger.info(
            "Topic already exists with slug '%s', returning id=%d",
            slug,
            topic_id,
        )
        return (topic_id, False) if return_meta else topic_id

    rows = execute_write(
        """
        INSERT INTO topic (slug, display_name, aliases, category, status)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id
        """,
        (slug, display_name, aliases, category, "watching"),
    )
    topic_id = rows[0]["id"]
    logger.info(
        "Created new topic id=%d slug='%s' display='%s' category=%s source=%s",
        topic_id,
        slug,
        display_name,
        category,
        source,
    )
    return (topic_id, True) if return_meta else topic_id


def _add_alias_if_new(topic_id: int, alias: str):
    normalized_alias = normalize_text(alias)
    if not normalized_alias:
        return

    rows = execute_query("SELECT aliases FROM topic WHERE id = %s", (topic_id,))
    if not rows:
        return

    current_aliases = rows[0]["aliases"] or []
    existing_normalized = {normalize_text(a) for a in current_aliases}

    if normalized_alias not in existing_normalized:
        execute_write(
            "UPDATE topic SET aliases = array_append(aliases, %s), updated_at = NOW() WHERE id = %s",
            (alias.strip(), topic_id),
        )
        logger.debug("Added alias '%s' to topic_id=%d", alias.strip(), topic_id)


def resolve_discovery(discovery_result: DiscoveryResult) -> Optional[int]:
    raw_title = discovery_result.raw_title
    if not raw_title or not raw_title.strip():
        logger.warning(
            "Empty raw_title in discovery from source=%s", discovery_result.source
        )
        return None

    topic_id = find_matching_topic(raw_title)

    if topic_id is not None:
        _add_alias_if_new(topic_id, raw_title)
        logger.info(
            "Resolved '%s' (source=%s) -> topic_id=%d",
            raw_title,
            discovery_result.source,
            topic_id,
        )
        return topic_id

    logger.info(
        "No existing topic for '%s' (source=%s), deferring creation",
        raw_title,
        discovery_result.source,
    )
    return None


def _count_distinct_sources(title: str, all_discoveries: list[DiscoveryResult]) -> int:
    normalized = normalize_text(title)
    sources = set()
    for d in all_discoveries:
        if normalize_text(d.raw_title) == normalized:
            sources.add(d.source)
    return len(sources)


def batch_resolve(discoveries: list[DiscoveryResult]) -> dict[str, int]:
    results = {}
    unresolved = []

    for disc in discoveries:
        raw = disc.raw_title
        if raw in results:
            continue

        topic_id = resolve_discovery(disc)
        if topic_id is not None:
            results[raw] = topic_id
        else:
            unresolved.append(disc)

    title_groups = defaultdict(list)
    for disc in unresolved:
        norm = normalize_text(disc.raw_title)
        title_groups[norm].append(disc)

    for norm, group in title_groups.items():
        representative = group[0]
        raw = representative.raw_title

        if raw in results:
            continue

        source_count = _count_distinct_sources(raw, discoveries)
        status = "active" if source_count >= 2 else "watching"

        topic_id = create_topic(
            title=raw,
            category=representative.category_context,
            source=representative.source,
        )

        if status == "active":
            execute_write(
                "UPDATE topic SET status = %s, updated_at = NOW() WHERE id = %s",
                (status, topic_id),
            )
            logger.info(
                "Promoted topic_id=%d to status='active' (seen on %d sources)",
                topic_id,
                source_count,
            )

        for disc in group:
            _add_alias_if_new(topic_id, disc.raw_title)

        for disc in group:
            results[disc.raw_title] = topic_id

    logger.info("Batch resolve complete: %d titles resolved", len(results))
    return results


def _load_google_trends_unresolved() -> list[DiscoveryResult]:
    rows = execute_query(
        """
        SELECT topic_title, query_category, growth_label
        FROM google_trends_discovery
        WHERE topic_id IS NULL
        ORDER BY discovery_date DESC
        """
    )
    discoveries = []
    for r in rows:
        discoveries.append(
            DiscoveryResult(
                source="google_trends",
                raw_title=r["topic_title"],
                confidence=0.7,
                growth_indicator=r.get("growth_label"),
                category_context=r.get("query_category"),
            )
        )
    return discoveries


def _load_kindle_unresolved() -> list[DiscoveryResult]:
    rows = execute_query(
        """
        SELECT id, category_name, category_path
        FROM kindle_category
        WHERE topic_id IS NULL AND tracked = TRUE
        """
    )
    discoveries = []
    for r in rows:
        discoveries.append(
            DiscoveryResult(
                source="kindle",
                raw_title=r["category_name"],
                confidence=0.7,
                category_context=r.get("category_path"),
                metadata={"category_id": r["id"]},
            )
        )
    return discoveries


def _load_reddit_unresolved() -> list[DiscoveryResult]:
    rows = execute_query(
        """
        SELECT id, subreddit, display_name, description
        FROM reddit_community
        WHERE topic_id IS NULL AND tracked = TRUE
        """
    )
    discoveries = []
    for r in rows:
        discoveries.append(
            DiscoveryResult(
                source="reddit",
                raw_title=r["display_name"] or r["subreddit"],
                confidence=0.7,
                category_context="reddit_community",
                metadata={"community_id": r["id"], "subreddit": r["subreddit"]},
            )
        )
    return discoveries


def _backfill_google_trends(title_to_topic: dict[str, int]):
    for raw_title, topic_id in title_to_topic.items():
        execute_write(
            """
            UPDATE google_trends_discovery
            SET topic_id = %s
            WHERE topic_title = %s AND topic_id IS NULL
            """,
            (topic_id, raw_title),
        )


def _backfill_kindle(
    title_to_topic: dict[str, int], discoveries: list[DiscoveryResult]
):
    for disc in discoveries:
        topic_id = title_to_topic.get(disc.raw_title)
        if topic_id is None:
            continue
        cat_id = disc.metadata.get("category_id") if disc.metadata else None
        if cat_id:
            execute_write(
                "UPDATE kindle_category SET topic_id = %s WHERE id = %s AND topic_id IS NULL",
                (topic_id, cat_id),
            )


def _backfill_reddit(
    title_to_topic: dict[str, int], discoveries: list[DiscoveryResult]
):
    for disc in discoveries:
        topic_id = title_to_topic.get(disc.raw_title)
        if topic_id is None:
            continue
        community_id = disc.metadata.get("community_id") if disc.metadata else None
        if community_id:
            execute_write(
                "UPDATE reddit_community SET topic_id = %s WHERE id = %s AND topic_id IS NULL",
                (topic_id, community_id),
            )


def resolve_all_pending():
    logger.info("Starting resolve_all_pending")

    gt_discoveries = _load_google_trends_unresolved()
    kindle_discoveries = _load_kindle_unresolved()
    reddit_discoveries = _load_reddit_unresolved()
    logger.info(
        "Loaded %d Google Trends, %d Kindle, %d Reddit unresolved discoveries",
        len(gt_discoveries),
        len(kindle_discoveries),
        len(reddit_discoveries),
    )

    all_discoveries = gt_discoveries + kindle_discoveries + reddit_discoveries

    if not all_discoveries:
        logger.info("No pending discoveries to resolve")
        return 0

    title_to_topic = batch_resolve(all_discoveries)

    gt_mapping = {
        title: tid
        for title, tid in title_to_topic.items()
        if any(
            d.source == "google_trends" and d.raw_title == title for d in gt_discoveries
        )
    }
    _backfill_google_trends(gt_mapping)
    _backfill_kindle(title_to_topic, kindle_discoveries)
    _backfill_reddit(title_to_topic, reddit_discoveries)

    logger.info(
        "resolve_all_pending complete: %d GT, %d Kindle, %d Reddit rows linked",
        len(gt_mapping),
        sum(1 for d in kindle_discoveries if d.raw_title in title_to_topic),
        sum(1 for d in reddit_discoveries if d.raw_title in title_to_topic),
    )
    return len(title_to_topic)
