import pytest
from fastapi import HTTPException

from api.routes import topics, watchlist


def _normalize_sql(sql: str) -> str:
    return " ".join(sql.split())


def test_watchlist_archived_hides_topics_without_signals_or_usable_source_history(
    monkeypatch,
):
    monkeypatch.setattr(watchlist, "watchlist_supported", lambda: True)
    monkeypatch.setattr(
        watchlist,
        "_safe_query",
        lambda sql, params=None: [
            {
                "id": 1,
                "display_name": "Dead Archived Topic",
                "category": "Books",
                "subcategory": None,
                "status": "active",
                "source_config": {"goodreads": {"book_id": "123"}},
                "has_signals": False,
                "snapshot_sources": {},
            },
            {
                "id": 2,
                "display_name": "Usable Archived Topic",
                "category": "Books",
                "subcategory": None,
                "status": "active",
                "source_config": {"keepa": {"asins": {"B000TEST": {}}}},
                "has_signals": False,
                "snapshot_sources": {"kindle": 5},
            },
        ],
    )

    response = watchlist.watchlist_archived()

    assert response == {
        "items": [
            {
                "id": 2,
                "display_name": "Usable Archived Topic",
                "category": "Books",
                "subcategory": None,
                "status": "active",
                "source_config": {"keepa": {"asins": {"B000TEST": {}}}},
                "has_signals": False,
                "snapshot_sources": {"kindle": 5},
            }
        ]
    }


def test_get_topic_rejects_archived_topics_without_backing_data(monkeypatch):
    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if "FROM topic WHERE id = %s" in normalized:
            return [
                {
                    "id": 9,
                    "slug": "dead-archived-topic",
                    "display_name": "Dead Archived Topic",
                    "description": None,
                    "category": "Books",
                    "subcategory": None,
                    "tags": None,
                    "status": "archived",
                    "source_config": {"goodreads": {"book_id": "123"}},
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
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(topics, "_safe_query", fake_query)

    with pytest.raises(HTTPException) as excinfo:
        topics.get_topic(9)

    assert excinfo.value.status_code == 404
    assert excinfo.value.detail == "Archived topic has no usable detail history"
