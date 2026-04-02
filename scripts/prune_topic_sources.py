from __future__ import annotations

import argparse
import json

from db.connection import execute_query, execute_write

# Backend mapping: source_config keys to the snapshot sources that prove a
# config has actually produced retained history. This is not the same as the
# frontend visibility map, which groups config keys into user-facing panels.
CONFIG_TO_SNAPSHOT_SOURCES = {
    "keepa": {"kindle"},
    "kindle": {"kindle"},
    "goodreads": {"goodreads"},
    "google_trends": {"google_trends"},
    "reddit": {"reddit"},
    "wikipedia": {"wikipedia"},
    "tiktok": {"tiktok"},
    "instagram": {"instagram"},
    "threads": {"threads"},
    "bluesky": {"bluesky"},
    "tumblr": {"tumblr"},
    "ao3": {"ao3"},
    "openlibrary": {"openlibrary"},
    "google_books": {"google_books"},
    "tmdb": {"tmdb"},
    "amazon_reviews": {"kindle"},
}


def parse_json_object(value) -> dict[str, object]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def has_meaningful_source_value(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return True
    if isinstance(value, list):
        return any(has_meaningful_source_value(item) for item in value)
    if isinstance(value, dict):
        if any(has_meaningful_source_value(item) for item in value.values()):
            return True
        return any(isinstance(key, str) and key.strip() for key in value.keys())
    return False


def normalized_snapshot_sources(value: object) -> set[str]:
    if isinstance(value, dict):
        return {str(source) for source, count in value.items() if int(count or 0) > 0}
    if isinstance(value, list):
        return {str(source) for source in value if str(source)}
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return set()
        return normalized_snapshot_sources(parsed)
    return set()


def dead_source_keys(
    source_config: dict[str, object] | None,
    snapshot_sources: set[str],
) -> list[str]:
    config = parse_json_object(source_config)
    dead_sources: list[str] = []
    for source, value in config.items():
        if not has_meaningful_source_value(value):
            continue
        expected_sources = CONFIG_TO_SNAPSHOT_SOURCES.get(source, {str(source)})
        if snapshot_sources.isdisjoint(expected_sources):
            dead_sources.append(str(source))
    return sorted(dead_sources)


def live_source_config(
    source_config: dict[str, object] | None,
    snapshot_sources: set[str],
) -> dict[str, object]:
    config = parse_json_object(source_config)
    dead_sources = set(dead_source_keys(config, snapshot_sources))
    return {
        source: value
        for source, value in config.items()
        if source not in dead_sources and has_meaningful_source_value(value)
    }


def _load_candidate_topics(topic_id: int | None = None) -> list[dict[str, object]]:
    clauses = ["t.status IN ('active', 'watching', 'archived')"]
    params: list[object] = []
    if topic_id is not None:
        clauses.append("t.id = %s")
        params.append(topic_id)

    return execute_query(
        f"""
        SELECT t.id AS topic_id,
               t.display_name,
               t.status,
               t.source_config,
               COALESCE(
                   JSONB_OBJECT_AGG(ss.source, ss.source_count)
                   FILTER (WHERE ss.source IS NOT NULL),
                   '{{}}'::jsonb
               ) AS snapshot_sources
        FROM topic t
        LEFT JOIN (
            SELECT topic_id, source, COUNT(*) AS source_count
            FROM signal_snapshot
            GROUP BY topic_id, source
        ) ss ON ss.topic_id = t.id
        WHERE {" AND ".join(clauses)}
        GROUP BY t.id, t.display_name, t.status, t.source_config
        ORDER BY t.id ASC
        """,
        params or None,
    )


def prune_topic_source_configs(
    *, topic_id: int | None = None, apply: bool = False
) -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    for row in _load_candidate_topics(topic_id):
        if row.get("status") != "archived":
            continue
        snapshot_sources = normalized_snapshot_sources(row.get("snapshot_sources"))
        config = parse_json_object(row.get("source_config"))
        dead_sources = dead_source_keys(config, snapshot_sources)
        if not dead_sources:
            continue
        next_config = {
            key: value for key, value in config.items() if key not in set(dead_sources)
        }
        if apply:
            execute_write(
                """
                UPDATE topic
                SET source_config = %s::jsonb,
                    updated_at = NOW()
                WHERE id = %s
                """,
                [json.dumps(next_config), row["topic_id"]],
            )
        results.append(
            {
                "topic_id": int(row["topic_id"]),
                "display_name": str(row["display_name"]),
                "dead_sources": dead_sources,
                "applied": apply,
            }
        )
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Prune dead topic.source_config entries with no backing snapshot data.",
    )
    parser.add_argument("--topic-id", type=int, help="Only inspect one topic")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Persist the pruned source_config instead of printing a dry run.",
    )
    args = parser.parse_args(argv)

    results = prune_topic_source_configs(topic_id=args.topic_id, apply=args.apply)
    print(
        json.dumps({"items": results, "apply": args.apply}, indent=2, sort_keys=False)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
