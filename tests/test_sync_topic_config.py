from scripts import sync_topic_config


def test_export_from_db_filters_removed_youtube_source(monkeypatch):
    queries = []

    def fake_execute_query(sql, _params=None):
        queries.append(sql)
        if "FROM topic WHERE status = 'active'" in sql:
            return [
                {
                    "id": 1,
                    "slug": "test-book",
                    "display_name": "Test Book",
                    "aliases": [],
                    "category": "books",
                    "subcategory": None,
                    "source_config": {
                        "goodreads": {"book_id": "123"},
                        "youtube": {"q": "old query", "start_year": 2020},
                    },
                }
            ]
        return []

    captured = {}

    monkeypatch.setattr(sync_topic_config, "execute_query", fake_execute_query)
    monkeypatch.setattr(
        sync_topic_config, "save_yaml", lambda data: captured.update(data)
    )

    data = sync_topic_config.export_from_db()

    assert "test-book" in data
    assert data["test-book"]["sources"] == {"goodreads": {"book_id": "123"}}
    assert "youtube" not in captured["test-book"]["sources"]
