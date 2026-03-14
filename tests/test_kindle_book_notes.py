from datetime import date, datetime, timezone

from fastapi.testclient import TestClient

from api.app import app
from api.routes import kindle as kindle_route
from api.services import kindle_books

client = TestClient(app)


def test_book_service_exports_build_book_summary():
    from api.services.kindle_books import build_book_summary

    assert callable(build_book_summary)


def test_book_summary_endpoint_includes_note_fields(monkeypatch):
    note_updated_at = datetime(2026, 3, 14, 15, 30, tzinfo=timezone.utc)

    def fake_query(sql, params=None):
        if "FROM kindle_book" in sql:
            assert "note" in sql
            assert "note_updated_at" in sql
            return [
                {
                    "id": 1,
                    "asin": "B000TEST",
                    "title": "Fourth Wing",
                    "author": "Rebecca Yarros",
                    "price": 4.99,
                    "kindle_unlimited": True,
                    "star_rating": 4.7,
                    "review_count": 1200,
                    "note": "TV rights angle worth checking",
                    "note_updated_at": note_updated_at,
                }
            ]
        if "MAX(snapshot_date)" in sql:
            return [{"latest_snapshot": date(2026, 3, 14)}]
        if "FROM discovery_alert" in sql:
            return []
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(kindle_books, "_safe_query", fake_query)
    monkeypatch.setattr(
        kindle_books, "_book_categories_with_timeline", lambda _book_id: []
    )
    monkeypatch.setattr(
        kindle_books,
        "_normalize_book_categories",
        lambda _categories: {
            "categories": [],
            "raw_categories": [],
            "category_note": None,
        },
    )
    monkeypatch.setattr(kindle_books, "_get_cached_corroboration", lambda _asin: None)

    response = client.get("/api/kindle/book/B000TEST/summary")

    assert response.status_code == 200
    body = response.json()
    assert body["book"]["note"] == "TV rights angle worth checking"
    assert body["book"]["note_updated_at"] == note_updated_at.isoformat()


def test_save_book_note_updates_book_by_asin(monkeypatch):
    updated_at = datetime(2026, 3, 14, 16, 0, tzinfo=timezone.utc)
    captured: dict[str, object] = {}

    def fake_write(sql, params=None):
        captured["sql"] = sql
        captured["params"] = params
        return [
            {
                "note": "Investigate adaptation chatter",
                "note_updated_at": updated_at,
            }
        ]

    monkeypatch.setattr(kindle_route, "_safe_write", fake_write)

    response = client.post(
        "/api/kindle/book/B000TEST/note",
        json={"note": "Investigate adaptation chatter"},
    )

    assert response.status_code == 200
    assert captured["params"] == ["Investigate adaptation chatter", "B000TEST"]
    assert response.json() == {
        "note": "Investigate adaptation chatter",
        "note_updated_at": updated_at.isoformat(),
    }


def test_save_book_note_clears_blank_input(monkeypatch):
    updated_at = datetime(2026, 3, 14, 16, 5, tzinfo=timezone.utc)
    captured: dict[str, object] = {}

    def fake_write(sql, params=None):
        captured["params"] = params
        return [{"note": None, "note_updated_at": updated_at}]

    monkeypatch.setattr(kindle_route, "_safe_write", fake_write)

    response = client.post("/api/kindle/book/B000TEST/note", json={"note": "   "})

    assert response.status_code == 200
    assert captured["params"] == [None, "B000TEST"]
    assert response.json() == {
        "note": None,
        "note_updated_at": updated_at.isoformat(),
    }


def test_save_book_note_returns_404_for_unknown_asin(monkeypatch):
    monkeypatch.setattr(kindle_route, "_safe_write", lambda _sql, _params=None: [])

    response = client.post("/api/kindle/book/MISSING/note", json={"note": "hello"})

    assert response.status_code == 404


def test_save_book_note_rejects_too_long_input(monkeypatch):
    def should_not_write(*_args, **_kwargs):
        raise AssertionError("note validation should reject before write")

    monkeypatch.setattr(kindle_route, "_safe_write", should_not_write)

    response = client.post("/api/kindle/book/B000TEST/note", json={"note": "x" * 10001})

    assert response.status_code == 422
