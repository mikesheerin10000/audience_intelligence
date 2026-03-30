from datetime import datetime, timezone

from fastapi.testclient import TestClient

from api.app import app
from api.routes import topics as topics_route

client = TestClient(app)


def test_topic_detail_includes_book_note_for_primary_asin_from_dict(monkeypatch):
    note_updated_at = datetime(2026, 3, 14, 18, 0, tzinfo=timezone.utc)

    def fake_query(sql, params=None):
        if "FROM topic" in sql:
            return [
                {
                    "id": 3380,
                    "slug": "fourth-wing",
                    "display_name": "Fourth Wing",
                    "description": None,
                    "category": "Books",
                    "subcategory": None,
                    "tags": None,
                    "status": "active",
                    "source_config": {
                        "keepa": {
                            "asins": {
                                "B000SECOND": "Secondary",
                                "A000FIRST": "Primary",
                            }
                        }
                    },
                    "first_detected": datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc),
                    "updated_at": datetime(2026, 3, 14, 12, 0, tzinfo=timezone.utc),
                }
            ]
        if "FROM kindle_book" in sql:
            assert params == ["A000FIRST"]
            return [
                {
                    "note": "Prioritize adaptation chatter",
                    "note_updated_at": note_updated_at,
                }
            ]
        if "FROM discovery_alert" in sql:
            assert params == [3380]
            return []
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(topics_route, "_safe_query", fake_query)

    response = client.get("/api/topics/3380")

    assert response.status_code == 200
    body = response.json()
    assert body["primary_asin"] == "A000FIRST"
    assert body["book_note"] == "Prioritize adaptation chatter"
    assert body["book_note_updated_at"] == note_updated_at.isoformat()


def test_topic_detail_returns_null_book_note_fields_without_kindle_asin(monkeypatch):
    def fake_query(sql, params=None):
        if "FROM topic" in sql:
            return [
                {
                    "id": 3380,
                    "slug": "fourth-wing",
                    "display_name": "Fourth Wing",
                    "description": None,
                    "category": "Books",
                    "subcategory": None,
                    "tags": None,
                    "status": "active",
                    "source_config": {"reddit": {"queries": ["fourth wing"]}},
                    "first_detected": datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc),
                    "updated_at": datetime(2026, 3, 14, 12, 0, tzinfo=timezone.utc),
                }
            ]
        if "FROM kindle_book" in sql:
            raise AssertionError(
                "topic without a keepa asin should not query kindle_book"
            )
        if "FROM discovery_alert" in sql:
            assert params == [3380]
            return []
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(topics_route, "_safe_query", fake_query)

    response = client.get("/api/topics/3380")

    assert response.status_code == 200
    body = response.json()
    assert body["primary_asin"] is None
    assert body["book_note"] is None
    assert body["book_note_updated_at"] is None
    assert body["web_intel_alert_id"] is None
    assert body["web_intel_summary"] is None


def test_topic_detail_includes_linked_web_intel_summary(monkeypatch):
    note_updated_at = datetime(2026, 3, 14, 18, 0, tzinfo=timezone.utc)

    def fake_query(sql, params=None):
        if "FROM topic" in sql:
            return [
                {
                    "id": 3380,
                    "slug": "fourth-wing",
                    "display_name": "Fourth Wing",
                    "description": None,
                    "category": "Books",
                    "subcategory": None,
                    "tags": None,
                    "status": "active",
                    "source_config": {
                        "keepa": {
                            "asins": {
                                "A000FIRST": "Primary",
                            }
                        }
                    },
                    "first_detected": datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc),
                    "updated_at": datetime(2026, 3, 14, 12, 0, tzinfo=timezone.utc),
                }
            ]
        if "FROM kindle_book" in sql:
            return [
                {
                    "note": "Prioritize adaptation chatter",
                    "note_updated_at": note_updated_at,
                }
            ]
        if "FROM discovery_alert" in sql:
            assert params == [3380]
            return [
                {
                    "web_intel_alert_id": 24819,
                    "web_intel_summary": "Trade coverage and reader chatter are both picking up.",
                }
            ]
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(topics_route, "_safe_query", fake_query)

    response = client.get("/api/topics/3380")

    assert response.status_code == 200
    body = response.json()
    assert body["web_intel_alert_id"] == 24819
    assert body["web_intel_summary"] == (
        "Trade coverage and reader chatter are both picking up."
    )
