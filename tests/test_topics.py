from api.routes import topics
from scripts import prune_topic_sources


def _normalize_sql(sql: str) -> str:
    return " ".join(sql.split())


def test_dead_source_keys_keep_keepa_when_kindle_snapshots_exist():
    dead_sources = prune_topic_sources.dead_source_keys(
        {
            "keepa": {"asins": {"B000TEST": {}}},
            "google_trends": {"query": "Fourth Wing"},
        },
        {"kindle"},
    )

    assert dead_sources == ["google_trends"]


def test_get_topic_prunes_dead_source_config_entries_from_response(monkeypatch):
    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if "FROM topic WHERE id = %s" in normalized:
            return [
                {
                    "id": 7,
                    "slug": "snapshot-backed-topic",
                    "display_name": "Snapshot-backed Topic",
                    "description": None,
                    "category": "Books",
                    "subcategory": None,
                    "tags": None,
                    "status": "active",
                    "source_config": {
                        "keepa": {"asins": {"B000TEST": {}}},
                        "google_trends": {"query": "snapshot-backed topic"},
                    },
                    "first_detected": "2026-01-01",
                    "updated_at": "2026-03-01",
                }
            ]
        if "FROM kindle_book" in normalized:
            return []
        if "FROM discovery_alert" in normalized:
            return []
        if (
            "FROM signal_snapshot" in normalized
            and "COUNT(*) AS source_count" in normalized
        ):
            return [{"source": "kindle", "source_count": 5}]
        if (
            "FROM signal_snapshot" in normalized
            and "DISTINCT ON (source, metric_name)" in normalized
        ):
            assert params == [
                7,
                ["google_trends", "reddit", "wikipedia", "goodreads"],
            ]
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(topics, "_safe_query", fake_query)

    response = topics.get_topic(7)

    assert response["source_config"] == {"keepa": {"asins": {"B000TEST": {}}}}


def test_prune_topic_source_configs_skips_non_archived_topics(monkeypatch):
    writes = []

    monkeypatch.setattr(
        prune_topic_sources,
        "_load_candidate_topics",
        lambda topic_id=None: [
            {
                "topic_id": 7,
                "display_name": "Active Topic",
                "status": "active",
                "source_config": {"goodreads": {"book_id": "123"}},
                "snapshot_sources": {},
            },
            {
                "topic_id": 8,
                "display_name": "Archived Topic",
                "status": "archived",
                "source_config": {"goodreads": {"book_id": "456"}},
                "snapshot_sources": {},
            },
        ],
    )
    monkeypatch.setattr(
        prune_topic_sources,
        "execute_write",
        lambda sql, params=None: writes.append((_normalize_sql(sql), params)),
    )

    result = prune_topic_sources.prune_topic_source_configs(apply=True)

    assert result == [
        {
            "topic_id": 8,
            "display_name": "Archived Topic",
            "dead_sources": ["goodreads"],
            "applied": True,
        }
    ]
    assert writes == [
        (
            "UPDATE topic SET source_config = %s::jsonb, updated_at = NOW() WHERE id = %s",
            ["{}", 8],
        )
    ]
