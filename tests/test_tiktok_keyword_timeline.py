from datetime import date

from fastapi.testclient import TestClient

import api.app as app_mod
from api.app import app
from api.routes.tiktok import keywords as keyword_route

client = TestClient(app)


def test_keyword_timeline_filters_generic_top_posts_with_book_author(monkeypatch):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", False)

    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if "FROM tiktok_keyword_daily d" in normalized:
            assert params == [3701]
            return [
                {
                    "snapshot_date": date(2026, 3, 28),
                    "post_count": 2,
                    "total_views": 4593,
                    "total_likes": 278,
                    "total_shares": 0,
                    "total_comments": 0,
                    "unique_creators": 2,
                    "avg_views": 2296.5,
                    "avg_likes": 139.0,
                }
            ]
        if (
            "SELECT snapshot_date, COALESCE(top_posts, '[]'::jsonb) as top_posts"
            in normalized
        ):
            assert params == [3701]
            return [
                {
                    "snapshot_date": date(2026, 3, 28),
                    "top_posts": [
                        {
                            "id": "good-1",
                            "author": "auth.michellenaomimosley",
                            "desc": "Rare Blend by Michelle Naomi Mosley is in KU now.",
                            "views": 2000,
                            "likes": 120,
                        },
                        {
                            "id": "bad-1",
                            "author": "jennifer1winget1",
                            "desc": "She is a rare blend of beauty, confidence, and calm.",
                            "views": 4489,
                            "likes": 271,
                        },
                    ],
                }
            ]
        if "LEFT JOIN tiktok_book_mention bm ON bm.topic_id = t.id" in normalized:
            assert params == [3701]
            return [
                {
                    "display_name": "Rare Blend",
                    "book_author": "Michelle Naomi Mosley",
                }
            ]
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(keyword_route, "_safe_query", fake_query)

    response = client.get("/api/tiktok/keyword-timeline?topic_id=3701")

    assert response.status_code == 200
    assert response.json()["items"] == [
        {
            "snapshot_date": "2026-03-28",
            "post_count": 2,
            "total_views": 4593,
            "total_likes": 278,
            "total_shares": 0,
            "total_comments": 0,
            "unique_creators": 2,
            "avg_views": 2296.5,
            "avg_likes": 139.0,
            "top_posts": [
                {
                    "id": "good-1",
                    "author": "auth.michellenaomimosley",
                    "desc": "Rare Blend by Michelle Naomi Mosley is in KU now.",
                    "views": 2000,
                    "likes": 120,
                }
            ],
        }
    ]


def test_keyword_timeline_zeroes_day_count_when_all_top_posts_are_filtered_out(
    monkeypatch,
):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", False)

    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if "FROM tiktok_keyword_daily d" in normalized:
            assert params == [3701]
            return [
                {
                    "snapshot_date": date(2026, 3, 29),
                    "post_count": 1,
                    "total_views": 4489,
                    "total_likes": 271,
                    "total_shares": 0,
                    "total_comments": 0,
                    "unique_creators": 1,
                    "avg_views": 4489.0,
                    "avg_likes": 271.0,
                }
            ]
        if (
            "SELECT snapshot_date, COALESCE(top_posts, '[]'::jsonb) as top_posts"
            in normalized
        ):
            assert params == [3701]
            return [
                {
                    "snapshot_date": date(2026, 3, 29),
                    "top_posts": [
                        {
                            "id": "bad-1",
                            "author": "jennifer1winget1",
                            "desc": "She is a rare blend of beauty, confidence, and calm.",
                            "views": 4489,
                            "likes": 271,
                        }
                    ],
                }
            ]
        if "LEFT JOIN tiktok_book_mention bm ON bm.topic_id = t.id" in normalized:
            assert params == [3701]
            return [
                {
                    "display_name": "Rare Blend",
                    "book_author": "Michelle Naomi Mosley",
                }
            ]
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(keyword_route, "_safe_query", fake_query)

    response = client.get("/api/tiktok/keyword-timeline?topic_id=3701")

    assert response.status_code == 200
    assert response.json()["items"] == [
        {
            "snapshot_date": "2026-03-29",
            "post_count": 0,
            "total_views": 4489,
            "total_likes": 271,
            "total_shares": 0,
            "total_comments": 0,
            "unique_creators": 1,
            "avg_views": 4489.0,
            "avg_likes": 271.0,
            "top_posts": [],
        }
    ]


def test_keyword_timeline_skips_context_queries_when_no_keyword_rows(monkeypatch):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", False)

    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if "FROM tiktok_keyword_daily d" in normalized:
            assert params == [3701]
            return []
        if (
            "SELECT snapshot_date, COALESCE(top_posts, '[]'::jsonb) as top_posts"
            in normalized
        ):
            raise AssertionError(
                "should not query top_posts when there are no keyword rows"
            )
        if "LEFT JOIN tiktok_book_mention bm ON bm.topic_id = t.id" in normalized:
            raise AssertionError(
                "should not query match context when there are no keyword rows"
            )
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(keyword_route, "_safe_query", fake_query)

    response = client.get("/api/tiktok/keyword-timeline?topic_id=3701")

    assert response.status_code == 200
    assert response.json()["items"] == []
