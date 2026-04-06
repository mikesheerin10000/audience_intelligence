from datetime import datetime, timezone

from fastapi.testclient import TestClient

from api.app import app
from api.routes import topics as topics_route

client = TestClient(app)


def test_topic_detail_keeps_linked_alert_ai_fields_and_adds_current_ai_fields(
    monkeypatch,
):
    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if "FROM topic" in normalized:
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
                    "source_config": {"goodreads": {"book_id": "61431922"}},
                    "first_detected": datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc),
                    "updated_at": datetime(2026, 4, 5, 3, 0, tzinfo=timezone.utc),
                }
            ]
        if (
            "FROM signal_snapshot" in normalized
            and "GROUP BY source" in normalized
            and "COUNT(*) AS source_count" in normalized
        ):
            return [
                {"source": "goodreads", "source_count": 3},
                {"source": "google_trends", "source_count": 4},
            ]
        if (
            "FROM signal_snapshot" in normalized
            and "DISTINCT ON (source, metric_name)" in normalized
        ):
            assert params == [
                3380,
                ["google_trends", "reddit", "wikipedia", "goodreads"],
            ]
            return [
                {
                    "source": "goodreads",
                    "metric_name": "total_reviews",
                    "metric_value": 9412.0,
                    "metadata": {"book_id": "61431922"},
                    "snapshot_date": "2026-04-05",
                    "captured_at": datetime(2026, 4, 5, 2, 20, tzinfo=timezone.utc),
                },
                {
                    "source": "goodreads",
                    "metric_name": "total_ratings",
                    "metric_value": 512881.0,
                    "metadata": {"book_id": "61431922"},
                    "snapshot_date": "2026-04-05",
                    "captured_at": datetime(2026, 4, 5, 2, 20, tzinfo=timezone.utc),
                },
                {
                    "source": "goodreads",
                    "metric_name": "avg_rating",
                    "metric_value": 4.58,
                    "metadata": {"book_id": "61431922"},
                    "snapshot_date": "2026-04-05",
                    "captured_at": datetime(2026, 4, 5, 2, 20, tzinfo=timezone.utc),
                },
            ]
        if "FROM kindle_book" in normalized:
            raise AssertionError("Goodreads-only topic should not query kindle_book")
        if "FROM discovery_alert" in normalized:
            return [
                {
                    "web_intel_alert_id": 24819,
                    "corroboration": {
                        "web_intel": {"buzz_summary": "Older linked alert summary."},
                    },
                    "web_intel_summary": "Older linked alert summary.",
                }
            ]
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(topics_route, "_safe_query", fake_query)

    response = client.get("/api/topics/3380")

    assert response.status_code == 200
    body = response.json()
    assert body["ai_digest"] == "Older linked alert summary."
    assert body["ai_corroboration"] == {
        "web_intel": {"buzz_summary": "Older linked alert summary."}
    }
    assert (
        body["current_ai_digest"]
        == "Goodreads shows 9,412 reviews and 512,881 ratings with an average rating of 4.58."
    )
    assert body["current_ai_corroboration"] == {
        "goodreads": {
            "total_reviews": 9412,
            "total_ratings": 512881,
            "avg_rating": 4.58,
            "signal_strength": "supporting",
            "snapshot_date": "2026-04-05",
            "source_api": "tracked_signal_snapshot",
        }
    }
    assert body["current_corroboration"] == body["current_ai_corroboration"]
    assert body["current_corroboration_updated_at"] == "2026-04-05T02:20:00+00:00"
    assert body["web_intel_summary"] == "Older linked alert summary."
    assert body["web_intel_alert_id"] == 24819
