from fastapi.testclient import TestClient

import api.app as app_mod
from api.app import app
from api.routes.kindle import search as kindle_search_route
from api.services import kindle_categories

client = TestClient(app)


def test_tracking_category_prefers_visible_cleaned_category():
    payload = {
        "categories": [
            {
                "category_id": 1,
                "category_name": "Fantasy",
                "data_points": 3,
                "timeline": [
                    {"snapshot_date": "2026-03-01", "bsr": 200, "price": 4.99}
                ],
            },
            {
                "category_id": 2,
                "category_name": "Romance",
                "data_points": 8,
                "timeline": [
                    {"snapshot_date": "2026-03-02", "bsr": 100, "price": 4.99}
                ],
            },
        ],
        "raw_categories": [
            {
                "category_id": 1,
                "amazon_node_id": "13354",
                "category_name": "Fantasy",
                "resolved_name": None,
                "visible_in_default": True,
                "data_points": 3,
                "timeline": [
                    {"snapshot_date": "2026-03-01", "bsr": 200, "price": 4.99}
                ],
                "note": None,
            },
            {
                "category_id": 99,
                "amazon_node_id": "8917424011",
                "category_name": "cat_8917424011",
                "resolved_name": None,
                "visible_in_default": False,
                "data_points": 10,
                "timeline": [{"snapshot_date": "2026-03-03", "bsr": 50, "price": 4.99}],
                "note": "hidden",
            },
            {
                "category_id": 2,
                "amazon_node_id": "555",
                "category_name": "Romance",
                "resolved_name": None,
                "visible_in_default": True,
                "data_points": 8,
                "timeline": [
                    {"snapshot_date": "2026-03-02", "bsr": 100, "price": 4.99}
                ],
                "note": None,
            },
        ],
    }

    assert kindle_categories._tracking_category_from_normalized(payload) == "Romance"


def test_tracking_category_returns_none_when_only_hidden_raw_nodes_exist():
    payload = {
        "categories": [
            {
                "category_id": 99,
                "category_name": "cat_8917424011",
                "data_points": 1,
                "timeline": [{"snapshot_date": "2026-03-03", "bsr": 50, "price": 4.99}],
            }
        ],
        "raw_categories": [
            {
                "category_id": 99,
                "amazon_node_id": "8917424011",
                "category_name": "cat_8917424011",
                "resolved_name": None,
                "visible_in_default": False,
                "data_points": 1,
                "timeline": [{"snapshot_date": "2026-03-03", "bsr": 50, "price": 4.99}],
                "note": "hidden",
            }
        ],
    }

    assert kindle_categories._tracking_category_from_normalized(payload) is None


def test_kindle_search_uses_tracking_category_and_tiktok_returns_null_category(
    monkeypatch,
):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", False)

    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if "FROM kindle_book kb" in normalized:
            return [
                {
                    "book_id": 10,
                    "asin": "B000TEST",
                    "title": "Fourth Wing",
                    "author": "Rebecca Yarros",
                    "kindle_unlimited": True,
                    "alert_id": None,
                    "alert_status": None,
                    "detected_date": None,
                    "bsr_current": None,
                    "bsr_improvement": None,
                    "alert_topic_id": None,
                    "watchlist_active": None,
                }
            ]
        if "FROM tiktok_book_mention" in normalized:
            return [
                {
                    "book_title": "Skybound",
                    "book_author": "N. Ray",
                    "post_count": 5,
                    "total_views": 900,
                    "topic_id": None,
                }
            ]
        raise AssertionError(f"Unexpected query: {normalized}")

    monkeypatch.setattr(kindle_search_route, "_safe_query", fake_query)
    monkeypatch.setattr(
        kindle_search_route,
        "_tracking_categories_for_book_ids",
        lambda book_ids: {10: "Romance"} if book_ids == [10] else {},
    )

    response = client.get("/api/kindle/search?q=wing&limit=2")

    assert response.status_code == 200
    assert response.json()["items"] == [
        {
            "book_id": 10,
            "asin": "B000TEST",
            "title": "Fourth Wing",
            "author": "Rebecca Yarros",
            "kindle_unlimited": True,
            "alert_id": None,
            "alert_status": None,
            "detected_date": None,
            "bsr_current": None,
            "bsr_improvement": None,
            "topic_id": None,
            "watchlist_active": None,
            "source": "kindle",
            "total_views": None,
            "post_count": None,
            "category": "Romance",
        },
        {
            "book_id": None,
            "asin": None,
            "title": "Skybound",
            "author": "N. Ray",
            "kindle_unlimited": None,
            "alert_id": None,
            "alert_status": None,
            "detected_date": None,
            "bsr_current": None,
            "bsr_improvement": None,
            "topic_id": None,
            "watchlist_active": None,
            "source": "tiktok",
            "total_views": 900,
            "post_count": 5,
            "category": None,
        },
    ]


def test_kindle_search_prefers_stored_display_category(monkeypatch):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", False)

    def fail_tracking_fallback(_book_ids: list[int]) -> dict[int, str | None]:
        raise AssertionError(
            "fallback lookup should not run when display category exists"
        )

    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if "FROM kindle_book kb" in normalized:
            return [
                {
                    "book_id": 10,
                    "asin": "B000TEST",
                    "title": "Fourth Wing",
                    "author": "Rebecca Yarros",
                    "display_category": "Romantic Comedy",
                    "kindle_unlimited": True,
                    "alert_id": None,
                    "alert_status": None,
                    "detected_date": None,
                    "bsr_current": None,
                    "bsr_improvement": None,
                    "alert_topic_id": None,
                    "watchlist_active": None,
                }
            ]
        if "FROM tiktok_book_mention" in normalized:
            return []
        raise AssertionError(f"Unexpected query: {normalized}")

    monkeypatch.setattr(kindle_search_route, "_safe_query", fake_query)
    monkeypatch.setattr(
        kindle_search_route,
        "_tracking_categories_for_book_ids",
        fail_tracking_fallback,
    )

    response = client.get("/api/kindle/search?q=wing&limit=1")

    assert response.status_code == 200
    assert response.json()["items"][0]["category"] == "Romantic Comedy"
