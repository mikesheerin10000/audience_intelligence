from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

import api.app as app_mod
import api.services.tiktok_books as tiktok_books_service
import engine.tiktok_book_detector as detector
from api.app import app
from api.routes.tiktok import books as tiktok_books_route
from engine.book_match import build_book_query_candidates, normalize_match_text

client = TestClient(app)


@pytest.fixture(autouse=True)
def _disable_auth(monkeypatch):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", False)
    monkeypatch.setattr(
        tiktok_books_service,
        "search_keepa_books",
        lambda *_args, **_kwargs: {"items": []},
        raising=False,
    )


def test_spiking_books_response_includes_group_ids(monkeypatch):
    today = date(2026, 3, 17)

    monkeypatch.setattr(
        tiktok_books_route._spiking_cache,
        "get_or_set",
        lambda _key, fn: fn(),
    )
    monkeypatch.setattr(tiktok_books_route, "_enrich_alert_status", lambda rows: None)
    monkeypatch.setattr(
        detector,
        "_bulk_books_and_groups",
        lambda: (
            [{"book_title": "Skybound", "book_author": "N. Ray"}],
            {
                "Skybound": [
                    {"id": 11, "name": "Romantasy"},
                    {"id": 12, "name": "BookTok General"},
                ]
            },
        ),
    )
    monkeypatch.setattr(
        detector,
        "_bulk_daily_activity",
        lambda _as_of_date: {
            "Skybound": [
                {
                    "snapshot_date": today - timedelta(days=20),
                    "post_count": 1,
                    "total_views": 100,
                },
                {
                    "snapshot_date": today - timedelta(days=10),
                    "post_count": 1,
                    "total_views": 120,
                },
                {
                    "snapshot_date": today - timedelta(days=1),
                    "post_count": 5,
                    "total_views": 900,
                },
            ]
        },
    )
    monkeypatch.setattr(
        detector, "date", type("FrozenDate", (), {"today": staticmethod(lambda: today)})
    )

    response = client.get("/api/tiktok/books/spiking")

    assert response.status_code == 200
    assert response.json()["items"] == [
        {
            "book_title": "Skybound",
            "book_author": "N. Ray",
            "spike_metric": "post_count",
            "current_value": 5.0,
            "avg_7d": 5.0,
            "avg_30d": 2.33,
            "improvement": 1.1429,
            "velocity_ratio": 2.14,
            "group_names": ["Romantasy", "BookTok General"],
            "group_ids": [11, 12],
            "detected_date": "2026-03-17",
        }
    ]


def test_trending_books_response_includes_group_ids(monkeypatch):
    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        assert "ARRAY_AGG(DISTINCT g.name) as group_names" in normalized
        assert "ARRAY_AGG(DISTINCT bm.group_id) as group_ids" in normalized
        return [
            {
                "book_title": "Skybound",
                "book_author": "N. Ray",
                "post_count": 8,
                "total_views": 350,
                "first_seen": "2026-02-01",
                "last_seen": "2026-03-15",
                "group_count": 2,
                "group_names": ["Romantasy", "BookTok General"],
                "group_ids": [11, 12],
                "topic_id": None,
                "first_group_id": 11,
                "velocity": 18,
            }
        ]

    monkeypatch.setattr(tiktok_books_route, "_safe_query", fake_query)
    monkeypatch.setattr(tiktok_books_route, "_enrich_alert_status", lambda rows: None)

    response = client.get("/api/tiktok/books/trending")

    assert response.status_code == 200
    assert response.json()["items"] == [
        {
            "book_title": "Skybound",
            "book_author": "N. Ray",
            "post_count": 8,
            "total_views": 350,
            "first_seen": "2026-02-01",
            "last_seen": "2026-03-15",
            "group_count": 2,
            "group_names": ["Romantasy", "BookTok General"],
            "group_ids": [11, 12],
            "topic_id": None,
            "first_group_id": 11,
            "velocity": 18,
        }
    ]


def test_book_detail_aggregates_multiple_group_ids(monkeypatch):
    def fake_query(sql, params=None):
        params = list(params or [])
        group_ids = [int(value) for value in params[1:] if isinstance(value, int)]
        normalized = " ".join(sql.split())

        mention_rows = {
            11: {
                "book_title": "Skybound",
                "book_author": "N. Ray",
                "post_count": 3,
                "total_views": 100,
                "first_seen": "2026-02-01",
                "last_seen": "2026-03-10",
                "topic_id": None,
            },
            12: {
                "book_title": "Skybound",
                "book_author": "N. Ray",
                "post_count": 5,
                "total_views": 250,
                "first_seen": "2026-02-05",
                "last_seen": "2026-03-15",
                "topic_id": 77,
            },
        }
        post_rows = {
            11: [
                {
                    "tiktok_id": "a1",
                    "hashtag": "romantasy",
                    "author_id": "reader1",
                    "author_name": "reader1",
                    "description": "Skybound rec",
                    "play_count": 150,
                    "digg_count": 15,
                    "share_count": 5,
                    "comment_count": 2,
                    "post_date": "2026-03-10",
                    "book_title": "Skybound",
                    "book_author": "N. Ray",
                    "group_id": 11,
                }
            ],
            12: [
                {
                    "tiktok_id": "b2",
                    "hashtag": "booktok",
                    "author_id": "reader2",
                    "author_name": "reader2",
                    "description": "Skybound blew up",
                    "play_count": 200,
                    "digg_count": 22,
                    "share_count": 7,
                    "comment_count": 4,
                    "post_date": "2026-03-15",
                    "book_title": "Skybound",
                    "book_author": "N. Ray",
                    "group_id": 12,
                }
            ],
        }

        if "FROM tiktok_book_mention" in normalized:
            return [
                mention_rows[group_id]
                for group_id in group_ids
                if group_id in mention_rows
            ]
        if "FROM tiktok_post" in normalized:
            assert "ORDER BY play_count DESC" in normalized
            assert "LIMIT 20" not in normalized
            rows = [
                row for group_id in group_ids for row in post_rows.get(group_id, [])
            ]
            return sorted(rows, key=lambda row: row["play_count"], reverse=True)
        if "FROM signal_snapshot" in normalized:
            return []
        if "FROM topic" in normalized:
            return []
        if "FROM tiktok_comment_signal" in normalized:
            return []
        raise AssertionError(f"Unexpected query: {normalized}")

    monkeypatch.setattr(tiktok_books_route, "_safe_query", fake_query)
    captured_match_args: list[tuple[str, str | None]] = []

    def fake_matches(title: str, author: str | None = None):
        captured_match_args.append((title, author))
        return []

    monkeypatch.setattr(tiktok_books_route, "_fuzzy_kindle_matches", fake_matches)

    response = client.get(
        "/api/tiktok/books/detail?book_title=Skybound&group_id=11&group_id=12"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["mention"] == {
        "book_title": "Skybound",
        "book_author": "N. Ray",
        "post_count": 8,
        "total_views": 350,
        "first_seen": "2026-02-01",
        "last_seen": "2026-03-15",
        "topic_id": 77,
    }
    assert [post["tiktok_id"] for post in body["posts"]] == ["b2", "a1"]
    assert body["kindle_matches"] == []
    assert body["adaptation_buzz_score"] is None
    assert body["adaptation_sample_comments"] == []
    assert captured_match_args == [("Skybound", "N. Ray")]


def test_book_detail_groups_duplicate_tiktok_posts_into_snapshot_history(monkeypatch):
    def fake_query(sql, params=None):
        params = list(params or [])
        group_ids = [int(value) for value in params[1:] if isinstance(value, int)]
        normalized = " ".join(sql.split())

        if "FROM tiktok_book_mention" in normalized:
            return [
                {
                    "book_title": "Skybound",
                    "book_author": "N. Ray",
                    "post_count": 4,
                    "total_views": 555,
                    "first_seen": "2026-02-01",
                    "last_seen": "2026-03-15",
                    "topic_id": None,
                }
            ]
        if "FROM tiktok_post" in normalized:
            return [
                {
                    "tiktok_id": "shared-video",
                    "hashtag": "romantasy",
                    "author_id": "reader1",
                    "author_name": "Reader One",
                    "description": "Skybound rec",
                    "play_count": 125,
                    "digg_count": 14,
                    "share_count": 3,
                    "comment_count": 2,
                    "post_date": "2026-02-20",
                    "snapshot_date": "2026-03-10",
                    "book_title": "Skybound",
                    "book_author": "N. Ray",
                    "group_id": group_ids[0],
                },
                {
                    "tiktok_id": "shared-video",
                    "hashtag": "booktok",
                    "author_id": "reader1",
                    "author_name": "Reader One",
                    "description": "Skybound rec",
                    "play_count": 180,
                    "digg_count": 18,
                    "share_count": 5,
                    "comment_count": 4,
                    "post_date": "2026-02-20",
                    "snapshot_date": "2026-03-15",
                    "book_title": "Skybound",
                    "book_author": "N. Ray",
                    "group_id": group_ids[1],
                },
                {
                    "tiktok_id": "solo-video",
                    "hashtag": "booktok",
                    "author_id": "reader2",
                    "author_name": "Reader Two",
                    "description": "Another Skybound rec",
                    "play_count": 160,
                    "digg_count": 20,
                    "share_count": 6,
                    "comment_count": 5,
                    "post_date": "2026-03-01",
                    "snapshot_date": "2026-03-14",
                    "book_title": "Skybound",
                    "book_author": "N. Ray",
                    "group_id": group_ids[1],
                },
            ]
        if "FROM signal_snapshot" in normalized:
            return []
        if "FROM topic" in normalized:
            return []
        if "FROM tiktok_comment_signal" in normalized:
            return []
        raise AssertionError(f"Unexpected query: {normalized}")

    monkeypatch.setattr(tiktok_books_route, "_safe_query", fake_query)
    monkeypatch.setattr(
        tiktok_books_route, "_fuzzy_kindle_matches", lambda _title, _author=None: []
    )

    response = client.get(
        "/api/tiktok/books/detail?book_title=Skybound&group_id=11&group_id=12"
    )

    assert response.status_code == 200
    assert response.json()["posts"] == [
        {
            "tiktok_id": "shared-video",
            "author_id": "reader1",
            "author_name": "Reader One",
            "description": "Skybound rec",
            "play_count": 180,
            "digg_count": 18,
            "share_count": 5,
            "comment_count": 4,
            "post_date": "2026-02-20",
            "snapshot_date": "2026-03-15",
            "book_title": "Skybound",
            "book_author": "N. Ray",
            "group_id": 12,
            "observation_count": 2,
            "oldest_observation_date": "2026-03-10",
            "newest_observation_date": "2026-03-15",
            "max_play_count": 180,
            "observations": [
                {
                    "tiktok_id": "shared-video",
                    "hashtag": "booktok",
                    "author_id": "reader1",
                    "author_name": "Reader One",
                    "description": "Skybound rec",
                    "play_count": 180,
                    "digg_count": 18,
                    "share_count": 5,
                    "comment_count": 4,
                    "post_date": "2026-02-20",
                    "snapshot_date": "2026-03-15",
                    "book_title": "Skybound",
                    "book_author": "N. Ray",
                    "group_id": 12,
                },
                {
                    "tiktok_id": "shared-video",
                    "hashtag": "romantasy",
                    "author_id": "reader1",
                    "author_name": "Reader One",
                    "description": "Skybound rec",
                    "play_count": 125,
                    "digg_count": 14,
                    "share_count": 3,
                    "comment_count": 2,
                    "post_date": "2026-02-20",
                    "snapshot_date": "2026-03-10",
                    "book_title": "Skybound",
                    "book_author": "N. Ray",
                    "group_id": 11,
                },
            ],
        },
        {
            "tiktok_id": "solo-video",
            "author_id": "reader2",
            "author_name": "Reader Two",
            "description": "Another Skybound rec",
            "play_count": 160,
            "digg_count": 20,
            "share_count": 6,
            "comment_count": 5,
            "post_date": "2026-03-01",
            "snapshot_date": "2026-03-14",
            "book_title": "Skybound",
            "book_author": "N. Ray",
            "group_id": 12,
            "observation_count": 1,
            "oldest_observation_date": "2026-03-14",
            "newest_observation_date": "2026-03-14",
            "max_play_count": 160,
            "observations": [
                {
                    "tiktok_id": "solo-video",
                    "hashtag": "booktok",
                    "author_id": "reader2",
                    "author_name": "Reader Two",
                    "description": "Another Skybound rec",
                    "play_count": 160,
                    "digg_count": 20,
                    "share_count": 6,
                    "comment_count": 5,
                    "post_date": "2026-03-01",
                    "snapshot_date": "2026-03-14",
                    "book_title": "Skybound",
                    "book_author": "N. Ray",
                    "group_id": 12,
                }
            ],
        },
    ]


def test_book_detail_applies_limit_after_grouping(monkeypatch):
    requested_group_ids = list(range(1, 22))

    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())

        if "FROM tiktok_book_mention" in normalized:
            return [
                {
                    "book_title": "Skybound",
                    "book_author": "N. Ray",
                    "post_count": 21,
                    "total_views": 999,
                    "first_seen": "2026-02-01",
                    "last_seen": "2026-03-15",
                    "topic_id": None,
                }
            ]
        if "FROM tiktok_post" in normalized:
            rows = [
                {
                    "tiktok_id": "shared-video",
                    "hashtag": f"group-{group_id}",
                    "author_id": "reader1",
                    "author_name": "Reader One",
                    "description": "Skybound rec",
                    "play_count": 500 - group_id,
                    "digg_count": 10 + group_id,
                    "share_count": 5,
                    "comment_count": 2,
                    "post_date": "2026-02-20",
                    "snapshot_date": f"2026-03-{group_id:02d}",
                    "book_title": "Skybound",
                    "book_author": "N. Ray",
                    "group_id": group_id,
                }
                for group_id in requested_group_ids[:20]
            ]
            rows.append(
                {
                    "tiktok_id": "unique-tail-video",
                    "hashtag": "group-21",
                    "author_id": "reader2",
                    "author_name": "Reader Two",
                    "description": "Another Skybound rec",
                    "play_count": 100,
                    "digg_count": 8,
                    "share_count": 1,
                    "comment_count": 1,
                    "post_date": "2026-03-01",
                    "snapshot_date": "2026-03-21",
                    "book_title": "Skybound",
                    "book_author": "N. Ray",
                    "group_id": 21,
                }
            )
            return rows[:20] if "LIMIT 20" in normalized else rows
        if "FROM signal_snapshot" in normalized:
            return []
        if "FROM topic" in normalized:
            return []
        if "FROM tiktok_comment_signal" in normalized:
            return []
        raise AssertionError(f"Unexpected query: {normalized}")

    monkeypatch.setattr(tiktok_books_route, "_safe_query", fake_query)
    monkeypatch.setattr(
        tiktok_books_route, "_fuzzy_kindle_matches", lambda _title, _author=None: []
    )

    query = "&".join(f"group_id={group_id}" for group_id in requested_group_ids)
    response = client.get(f"/api/tiktok/books/detail?book_title=Skybound&{query}")

    assert response.status_code == 200
    assert [post["tiktok_id"] for post in response.json()["posts"]] == [
        "shared-video",
        "unique-tail-video",
    ]


def test_book_detail_handles_missing_single_group_mention(monkeypatch):
    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if "FROM tiktok_book_mention" in normalized:
            return []
        if "FROM tiktok_post" in normalized:
            return []
        if "FROM signal_snapshot" in normalized:
            return []
        if "FROM topic" in normalized:
            return []
        if "FROM tiktok_comment_signal" in normalized:
            return []
        raise AssertionError(f"Unexpected query: {normalized}")

    monkeypatch.setattr(tiktok_books_route, "_safe_query", fake_query)
    monkeypatch.setattr(
        tiktok_books_route, "_fuzzy_kindle_matches", lambda _title, _author=None: []
    )

    response = client.get("/api/tiktok/books/detail?book_title=Skybound&group_id=11")

    assert response.status_code == 200
    body = response.json()
    assert body["mention"] is None
    assert body["posts"] == []
    assert body["kindle_matches"] == []
    assert body["adaptation_buzz_score"] is None
    assert body["adaptation_sample_comments"] == []


def test_book_detail_formats_comment_signal_query_for_multiple_group_ids(monkeypatch):
    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if "FROM tiktok_book_mention" in normalized:
            return [
                {
                    "book_title": "Skybound",
                    "book_author": "N. Ray",
                    "post_count": 8,
                    "total_views": 350,
                    "first_seen": "2026-02-01",
                    "last_seen": "2026-03-15",
                    "topic_id": None,
                }
            ]
        if "FROM tiktok_post" in normalized:
            return []
        if "FROM tiktok_comment_signal" in normalized:
            assert "{group_placeholders}" not in sql
            assert "p.group_id IN (%s, %s)" in normalized
            return [
                {
                    "adaptation_buzz_score": 40.0,
                    "top_keywords": [],
                    "sample_comments": ["Needs a movie", "Netflix when?"],
                    "total_comments_analyzed": 12,
                    "analyzed_at": "2026-03-17T00:00:00",
                }
            ]
        if "FROM signal_snapshot" in normalized:
            return []
        if "FROM topic" in normalized:
            return []
        raise AssertionError(f"Unexpected query: {normalized}")

    monkeypatch.setattr(tiktok_books_route, "_safe_query", fake_query)
    monkeypatch.setattr(
        tiktok_books_route, "_fuzzy_kindle_matches", lambda _title, _author=None: []
    )

    response = client.get(
        "/api/tiktok/books/detail?book_title=Skybound&group_id=11&group_id=12"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["adaptation_buzz_score"] == 40.0
    assert body["adaptation_sample_comments"] == ["Needs a movie", "Netflix when?"]


def test_book_detail_returns_async_corroboration_metadata(monkeypatch):
    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if "FROM tiktok_book_mention" in normalized:
            return [
                {
                    "book_title": "Skybound",
                    "book_author": "N. Ray",
                    "post_count": 8,
                    "total_views": 350,
                    "first_seen": "2026-02-01",
                    "last_seen": "2026-03-15",
                    "topic_id": None,
                }
            ]
        if "FROM tiktok_post" in normalized:
            return []
        if "FROM signal_snapshot" in normalized:
            return []
        if "FROM topic" in normalized:
            return []
        if "FROM tiktok_comment_signal" in normalized:
            return []
        raise AssertionError(f"Unexpected query: {normalized}")

    monkeypatch.setattr(tiktok_books_route, "_safe_query", fake_query)
    monkeypatch.setattr(
        tiktok_books_route, "_fuzzy_kindle_matches", lambda _title, _author=None: []
    )
    monkeypatch.setattr(
        tiktok_books_route,
        "_get_tiktok_book_corroboration_state",
        lambda title, author, group_ids: {
            "status": "pending",
            "updated_at": "2026-03-28T12:00:00Z",
            "source_statuses": {
                "google_trends": {"status": "pending"},
                "reddit": {"status": "matched"},
                "web_intel": {"status": "unavailable"},
            },
            "corroboration": {"reddit": {"recent_posts": 3, "unique_subreddits": 2}},
        },
        raising=False,
    )

    response = client.get("/api/tiktok/books/detail?book_title=Skybound&group_id=11")

    assert response.status_code == 200
    body = response.json()
    assert body["corroboration"] == {
        "reddit": {"recent_posts": 3, "unique_subreddits": 2}
    }
    assert body["corroboration_state"] == "pending"
    assert body["corroboration_updated_at"] == "2026-03-28T12:00:00Z"
    assert body["corroboration_source_statuses"] == {
        "google_trends": {"status": "pending"},
        "reddit": {"status": "matched"},
        "web_intel": {"status": "unavailable"},
    }


def test_book_detail_ready_corroboration_does_not_merge_stale_stored_sources(
    monkeypatch,
):
    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if "FROM tiktok_book_mention" in normalized:
            return [
                {
                    "book_title": "Skybound",
                    "book_author": "N. Ray",
                    "post_count": 8,
                    "total_views": 350,
                    "first_seen": "2026-02-01",
                    "last_seen": "2026-03-15",
                    "topic_id": 77,
                }
            ]
        if "FROM tiktok_post" in normalized:
            return []
        if "FROM signal_snapshot" in normalized:
            return []
        if "SELECT source_config->'keepa'->'asins' as asins_val" in normalized:
            return [{"asins_val": ["B0SKY"]}]
        if "FROM discovery_alert" in normalized:
            return [
                {
                    "corroboration": {
                        "reddit": {
                            "recent_posts": 5,
                            "unique_subreddits": 2,
                        }
                    }
                }
            ]
        if "FROM tiktok_comment_signal" in normalized:
            return []
        raise AssertionError(f"Unexpected query: {normalized}")

    monkeypatch.setattr(tiktok_books_route, "_safe_query", fake_query)
    monkeypatch.setattr(
        tiktok_books_route, "_fuzzy_kindle_matches", lambda _title, _author=None: []
    )
    monkeypatch.setattr(
        tiktok_books_route,
        "_get_tiktok_book_corroboration_state",
        lambda title, author, group_ids: {
            "status": "ready",
            "updated_at": "2026-03-28T12:05:00Z",
            "source_statuses": {
                "google_trends": {"status": "matched"},
                "reddit": {"status": "empty"},
            },
            "corroboration": {"google_trends": {"recent_avg": 48}},
        },
        raising=False,
    )

    response = client.get("/api/tiktok/books/detail?book_title=Skybound&group_id=11")

    assert response.status_code == 200
    body = response.json()
    assert body["corroboration"] == {"google_trends": {"recent_avg": 48}}
    assert body["corroboration_source_statuses"] == {
        "google_trends": {"status": "matched"},
        "reddit": {"status": "empty"},
    }


def test_fuzzy_kindle_matches_prefers_author_supported_title_matches(monkeypatch):
    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if "FROM kindle_book" not in normalized:
            raise AssertionError(f"Unexpected query: {normalized}")

        title_param = params[0]
        assert title_param == "%Behind Closed Doors%"
        return [
            {
                "id": 1,
                "asin": "B0GOOD",
                "title": "Behind Closed Doors (Kept in Paradise)",
                "author": "Rose, Shain",
            },
            {
                "id": 2,
                "asin": "B0WRONG",
                "title": "Behind Closed Doors",
                "author": "B. A. Paris",
            },
        ]

    monkeypatch.setattr(tiktok_books_service, "_safe_query", fake_query)

    matches = tiktok_books_service._fuzzy_kindle_matches(
        "Behind Closed Doors", author="Shain Rose"
    )

    assert [match["asin"] for match in matches] == ["B0GOOD", "B0WRONG"]
    assert matches[0]["score"] > matches[1]["score"]


def test_corroborate_kindle_prefers_author_supported_match(monkeypatch):
    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if (
            normalized
            == "SELECT id, asin, title, author FROM kindle_book WHERE title ILIKE %s ESCAPE '\\' ORDER BY id LIMIT %s"
        ):
            return [
                {
                    "id": 1,
                    "asin": "B0WRONG",
                    "title": "Behind Closed Doors",
                    "author": "B. A. Paris",
                },
                {
                    "id": 2,
                    "asin": "B0RIGHT",
                    "title": "Behind Closed Doors (Kept in Paradise)",
                    "author": "Rose, Shain",
                },
            ]
        if normalized == "SELECT id, asin, title, author FROM kindle_book ORDER BY id":
            return []
        if "FROM kindle_ranking" in normalized:
            assert params[0] == 2
            return [
                {"snapshot_date": date(2026, 3, 1), "best_bsr": 1500},
                {"snapshot_date": date(2026, 3, 2), "best_bsr": 1200},
            ]
        raise AssertionError(f"Unexpected query: {normalized}")

    monkeypatch.setattr(detector, "execute_query", fake_query)

    payload = detector._corroborate_kindle(
        "Behind Closed Doors",
        author="Shain Rose",
        as_of_date=date(2026, 3, 2),
    )

    assert payload is not None
    assert payload["asin"] == "B0RIGHT"
    assert payload["matched_title"] == "Behind Closed Doors (Kept in Paradise)"


def test_fuzzy_kindle_matches_suppresses_weak_false_positives(monkeypatch):
    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if (
            normalized
            == "SELECT id, asin, title, author FROM kindle_book WHERE title ILIKE %s ESCAPE '\\' ORDER BY id LIMIT %s"
        ):
            return []
        if normalized == "SELECT id, asin, title, author FROM kindle_book ORDER BY id":
            return [
                {
                    "id": 1,
                    "asin": "0060929383",
                    "title": "More Tales of the City",
                    "author": "Maupin, Armistead",
                },
                {
                    "id": 2,
                    "asin": "B0ALT",
                    "title": "As It Happens",
                    "author": "Someone Else",
                },
            ]
        raise AssertionError(f"Unexpected query: {normalized}")

    monkeypatch.setattr(tiktok_books_service, "_safe_query", fake_query)

    matches = tiktok_books_service._fuzzy_kindle_matches(
        "Crescent City", author="Sarah J. Maas"
    )

    assert matches == []


def test_fuzzy_kindle_matches_keeps_global_fallback_when_direct_candidates_are_truncated(
    monkeypatch,
):
    direct_candidates = [
        {
            "id": idx,
            "asin": f"B0JUNK{idx:02d}",
            "title": f"Love Story Volume {idx}",
            "author": "Someone Else",
        }
        for idx in range(1, 26)
    ]

    all_books = [
        *direct_candidates,
        {
            "id": 200,
            "asin": "B0RIGHT",
            "title": "Love Story",
            "author": "Taylor Swift",
        },
    ]

    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if (
            normalized
            == "SELECT id, asin, title, author FROM kindle_book WHERE title ILIKE %s ESCAPE '\\' ORDER BY id LIMIT %s"
        ):
            return direct_candidates
        if normalized == "SELECT id, asin, title, author FROM kindle_book ORDER BY id":
            return all_books
        raise AssertionError(f"Unexpected query: {normalized}")

    monkeypatch.setattr(tiktok_books_service, "_safe_query", fake_query)

    matches = tiktok_books_service._fuzzy_kindle_matches(
        "Love Story", author="Taylor Swift"
    )

    assert matches[0]["asin"] == "B0RIGHT"


def test_fuzzy_kindle_matches_preserves_unicode_titles_and_authors(monkeypatch):
    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if (
            normalized
            == "SELECT id, asin, title, author FROM kindle_book WHERE title ILIKE %s ESCAPE '\\' ORDER BY id LIMIT %s"
        ):
            return []
        if normalized == "SELECT id, asin, title, author FROM kindle_book ORDER BY id":
            return [
                {
                    "id": 1,
                    "asin": "B0UNICODE",
                    "title": "東京",
                    "author": "山田太郎",
                }
            ]
        raise AssertionError(f"Unexpected query: {normalized}")

    monkeypatch.setattr(tiktok_books_service, "_safe_query", fake_query)

    matches = tiktok_books_service._fuzzy_kindle_matches("東京", author="山田太郎")

    assert [match["asin"] for match in matches] == ["B0UNICODE"]


def test_fuzzy_kindle_matches_falls_back_to_keepa_when_local_matches_are_empty(
    monkeypatch,
):
    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if (
            normalized
            == "SELECT id, asin, title, author FROM kindle_book WHERE title ILIKE %s ESCAPE '\\' ORDER BY id LIMIT %s"
        ):
            return []
        if normalized == "SELECT id, asin, title, author FROM kindle_book ORDER BY id":
            return []
        raise AssertionError(f"Unexpected query: {normalized}")

    monkeypatch.setattr(tiktok_books_service, "_safe_query", fake_query)
    monkeypatch.setattr(
        tiktok_books_service,
        "search_keepa_books",
        lambda q, limit=5: {
            "items": [
                {
                    "asin": "B0KEEPA",
                    "title": "Crescent City",
                    "author": "Sarah J. Maas",
                    "image_url": None,
                    "score": 97,
                }
            ]
        },
        raising=False,
    )

    matches = tiktok_books_service._fuzzy_kindle_matches(
        "Crescent City", author="Sarah J. Maas"
    )

    assert len(matches) == 1
    assert matches[0]["asin"] == "B0KEEPA"
    assert matches[0]["title"] == "Crescent City"
    assert matches[0]["author"] == "Sarah J. Maas"
    assert matches[0]["score"] == 97


def test_fuzzy_kindle_matches_caps_keepa_scores_at_100(monkeypatch):
    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if (
            normalized
            == "SELECT id, asin, title, author FROM kindle_book WHERE title ILIKE %s ESCAPE '\\' ORDER BY id LIMIT %s"
        ):
            return []
        if normalized == "SELECT id, asin, title, author FROM kindle_book ORDER BY id":
            return []
        raise AssertionError(f"Unexpected query: {normalized}")

    monkeypatch.setattr(tiktok_books_service, "_safe_query", fake_query)
    monkeypatch.setattr(
        tiktok_books_service,
        "search_keepa_books",
        lambda q, limit=5: {
            "items": [
                {
                    "asin": "4059278343",
                    "title": "Crescent City Series Collection 3 Books Set",
                    "author": "Sarah J. Maas",
                    "image_url": None,
                    "score": 145,
                }
            ]
        },
        raising=False,
    )

    matches = tiktok_books_service._fuzzy_kindle_matches(
        "Crescent City", author="Sarah J. Maas"
    )

    assert len(matches) == 1
    assert matches[0]["score"] == 100


def test_fuzzy_kindle_matches_retries_title_only_when_author_query_is_weak(
    monkeypatch,
):
    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if (
            normalized
            == "SELECT id, asin, title, author FROM kindle_book WHERE title ILIKE %s ESCAPE '\\' ORDER BY id LIMIT %s"
        ):
            return []
        if normalized == "SELECT id, asin, title, author FROM kindle_book ORDER BY id":
            return []
        raise AssertionError(f"Unexpected query: {normalized}")

    keepa_calls: list[str] = []

    def fake_keepa_search(q, limit=5):
        keepa_calls.append(q)
        if q == "Crescent City Sarah J. Maas":
            return {
                "items": [
                    {
                        "asin": "B0JUNK",
                        "title": "More Tales of the City",
                        "author": "Maupin, Armistead",
                        "image_url": None,
                        "score": 12,
                    }
                ],
                "meta": {"used_ranked_fallback": True},
            }
        if q == "Crescent City":
            return {
                "items": [
                    {
                        "asin": "B0RIGHT",
                        "title": "Crescent City",
                        "author": "Sarah J. Maas",
                        "image_url": None,
                        "score": 97,
                    }
                ],
                "meta": {"used_ranked_fallback": False},
            }
        raise AssertionError(f"Unexpected Keepa query: {q}")

    monkeypatch.setattr(tiktok_books_service, "_safe_query", fake_query)
    monkeypatch.setattr(
        tiktok_books_service,
        "search_keepa_books",
        fake_keepa_search,
        raising=False,
    )

    matches = tiktok_books_service._fuzzy_kindle_matches(
        "Crescent City", author="Sarah J. Maas"
    )

    assert keepa_calls == ["Crescent City Sarah J. Maas", "Crescent City"]
    assert [match["asin"] for match in matches] == ["B0RIGHT"]


def test_fuzzy_kindle_matches_keepa_fallback_uses_only_full_title_queries(
    monkeypatch,
):
    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if (
            normalized
            == "SELECT id, asin, title, author FROM kindle_book WHERE title ILIKE %s ESCAPE '\\' ORDER BY id LIMIT %s"
        ):
            return []
        if normalized == "SELECT id, asin, title, author FROM kindle_book ORDER BY id":
            return []
        raise AssertionError(f"Unexpected query: {normalized}")

    keepa_calls: list[str] = []

    def fake_keepa_search(q, limit=5):
        keepa_calls.append(q)
        return {
            "items": [
                {
                    "asin": "B0WEAK",
                    "title": "Some Candidate",
                    "author": "Someone",
                    "image_url": None,
                    "score": 10,
                }
            ],
            "meta": {"used_ranked_fallback": True},
        }

    monkeypatch.setattr(tiktok_books_service, "_safe_query", fake_query)
    monkeypatch.setattr(
        tiktok_books_service,
        "search_keepa_books",
        fake_keepa_search,
        raising=False,
    )

    matches = tiktok_books_service._fuzzy_kindle_matches(
        "Miles High: A Motorcycle Club Romance (The Grimm Tales of Smoky Vale Book 4)",
        author="Gianni Holmes",
    )

    assert keepa_calls == [
        "Miles High: A Motorcycle Club Romance (The Grimm Tales of Smoky Vale Book 4) Gianni Holmes",
        "Miles High: A Motorcycle Club Romance (The Grimm Tales of Smoky Vale Book 4)",
    ]
    assert [match["asin"] for match in matches] == ["B0WEAK"]


def test_build_book_query_candidates_strips_series_and_subtitle():
    assert build_book_query_candidates(
        "Miles High: A Motorcycle Club Romance (The Grimm Tales of Smoky Vale Book 4)",
        "Gianni Holmes",
    ) == [
        "Miles High: A Motorcycle Club Romance (The Grimm Tales of Smoky Vale Book 4) Gianni Holmes",
        "Miles High Gianni Holmes",
        "Miles High: A Motorcycle Club Romance (The Grimm Tales of Smoky Vale Book 4)",
        "Miles High",
    ]


def test_normalize_match_text_preserves_unicode():
    assert normalize_match_text("東京") == "東京"


def test_track_book_from_aggregate_updates_all_contributing_groups(monkeypatch):
    captured_writes: list[tuple[str, list[object]]] = []

    monkeypatch.setattr(
        "engine.topic_resolver.create_topic", lambda *_args, **_kwargs: 91
    )
    monkeypatch.setattr(tiktok_books_route, "_safe_query", lambda *_args, **_kwargs: [])

    def fake_write(sql, params=None):
        captured_writes.append((" ".join(sql.split()), list(params or [])))

    monkeypatch.setattr(tiktok_books_route, "_safe_write", fake_write)

    response = client.post(
        "/api/tiktok/books/track",
        json={"book_title": "Skybound", "group_ids": [11, 12]},
    )

    assert response.status_code == 200
    assert response.json() == {"topic_id": 91, "job_id": None}
    assert any(
        "UPDATE tiktok_book_mention SET topic_id = %s WHERE book_title = %s AND group_id IN (%s, %s) AND topic_id IS NULL"
        in sql
        and params == [91, "Skybound", 11, 12]
        for sql, params in captured_writes
    )


def test_track_book_primes_async_corroboration_without_blocking(monkeypatch):
    prime_calls: list[tuple[str, str | None, list[int]]] = []

    monkeypatch.setattr(
        "engine.topic_resolver.create_topic", lambda *_args, **_kwargs: 91
    )
    monkeypatch.setattr(tiktok_books_route, "_safe_query", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(tiktok_books_route, "_safe_write", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(
        tiktok_books_route,
        "_prime_tiktok_book_corroboration",
        lambda title, author, group_ids: prime_calls.append(
            (title, author, list(group_ids))
        ),
        raising=False,
    )

    response = client.post(
        "/api/tiktok/books/track",
        json={
            "book_title": "Skybound",
            "book_author": "N. Ray",
            "group_ids": [11, 12],
        },
    )

    assert response.status_code == 200
    assert response.json() == {"topic_id": 91, "job_id": None}
    assert prime_calls == [("Skybound", "N. Ray", [11, 12])]


def test_run_tiktok_book_corroboration_job_records_error_source_statuses(monkeypatch):
    key = tiktok_books_service._tiktok_book_corroboration_key("Skybound", "N. Ray", ())
    tiktok_books_service._tiktok_book_corroboration_cache.invalidate()
    tiktok_books_service._tiktok_book_corroboration_inflight.clear()
    monkeypatch.setattr(tiktok_books_service, "_source_available", lambda _source: True)
    monkeypatch.setattr(
        "engine.tiktok_book_detector.run_tiktok_book_corroboration",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("boom")),
    )

    tiktok_books_service._run_tiktok_book_corroboration_job(key, "Skybound", "N. Ray")

    payload = tiktok_books_service._tiktok_book_corroboration_cache.get(key)
    assert payload == {
        "status": "error",
        "updated_at": payload["updated_at"],
        "source_statuses": {
            "google_trends": {"status": "error"},
            "serpapi_news": {"status": "error"},
            "serpapi_organic": {"status": "error"},
            "wikipedia": {"status": "error"},
            "reddit": {"status": "error"},
            "kindle": {"status": "error"},
            "web_intel": {"status": "error"},
            "instagram": {"status": "disabled"},
        },
        "corroboration": None,
    }


def test_run_tiktok_book_corroboration_job_keeps_instagram_disabled_for_detail(
    monkeypatch,
):
    key = tiktok_books_service._tiktok_book_corroboration_key("Skybound", "N. Ray", ())
    tiktok_books_service._tiktok_book_corroboration_cache.invalidate()
    tiktok_books_service._tiktok_book_corroboration_inflight.clear()
    captured = {}

    def fake_run(title, author, as_of_date=None, include_instagram=False):
        captured["title"] = title
        captured["author"] = author
        captured["as_of_date"] = as_of_date
        captured["include_instagram"] = include_instagram
        return {
            "corroboration": None,
            "source_statuses": {"instagram": {"status": "disabled"}},
        }

    monkeypatch.setattr(
        "engine.tiktok_book_detector.run_tiktok_book_corroboration",
        fake_run,
    )

    tiktok_books_service._run_tiktok_book_corroboration_job(key, "Skybound", "N. Ray")

    payload = tiktok_books_service._tiktok_book_corroboration_cache.get(key)
    assert captured == {
        "title": "Skybound",
        "author": "N. Ray",
        "as_of_date": None,
        "include_instagram": False,
    }
    assert payload == {
        "status": "ready",
        "updated_at": payload["updated_at"],
        "source_statuses": {"instagram": {"status": "disabled"}},
        "corroboration": None,
    }


def test_prime_tiktok_book_corroboration_marks_instagram_disabled_while_pending():
    tiktok_books_service._tiktok_book_corroboration_cache.invalidate()
    tiktok_books_service._tiktok_book_corroboration_inflight.clear()

    payload = tiktok_books_service._prime_tiktok_book_corroboration(
        "Skybound",
        "N. Ray",
        (),
    )

    assert payload["status"] == "pending"
    assert payload["source_statuses"]["instagram"] == {"status": "disabled"}


def test_run_tiktok_book_corroboration_reports_source_statuses_without_youtube(
    monkeypatch,
):
    monkeypatch.setattr(
        detector,
        "_tiktok_book_source_available",
        lambda _source: True,
    )
    monkeypatch.setattr(
        detector,
        "corroborate_google_trends",
        lambda *_args, **_kwargs: {"recent_avg": 55},
    )
    monkeypatch.setattr(
        detector,
        "corroborate_serpapi_news",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        detector,
        "corroborate_serpapi_organic",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        detector, "corroborate_wikipedia", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(
        detector,
        "corroborate_reddit",
        lambda *_args, **_kwargs: {
            "recent_posts": 6,
            "unique_subreddits": 2,
            "match_confidence": 0.82,
            "ambiguous_match": True,
        },
    )
    monkeypatch.setattr(detector, "_corroborate_kindle", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        detector,
        "corroborate_web_intel",
        lambda *_args, **_kwargs: {
            "buzz_summary": "A focused fandom keeps recirculating the title.",
            "signal_strength": "moderate",
        },
    )
    instagram_calls = {"count": 0}
    monkeypatch.setattr(
        detector,
        "corroborate_instagram_for_book",
        lambda *_args, **_kwargs: (
            instagram_calls.__setitem__("count", instagram_calls["count"] + 1)
            or {"status": "empty", "summary": {"sample_post_count": 0}}
        ),
    )
    payload = detector.run_tiktok_book_corroboration("Skybound", "N. Ray")

    assert instagram_calls["count"] == 0
    assert payload["corroboration"] == {
        "google_trends": {"recent_avg": 55},
        "web_intel": {
            "buzz_summary": "A focused fandom keeps recirculating the title.",
            "signal_strength": "moderate",
        },
    }
    assert payload["source_statuses"] == {
        "google_trends": {"status": "matched"},
        "serpapi_news": {"status": "empty"},
        "serpapi_organic": {"status": "empty"},
        "wikipedia": {"status": "empty"},
        "reddit": {"status": "filtered_ambiguous"},
        "kindle": {"status": "empty"},
        "web_intel": {"status": "matched"},
        "instagram": {"status": "disabled"},
    }


def test_run_tiktok_book_corroboration_can_include_instagram_when_enabled(
    monkeypatch,
):
    monkeypatch.setattr(
        detector,
        "_tiktok_book_source_available",
        lambda _source: True,
    )
    monkeypatch.setattr(
        detector,
        "corroborate_google_trends",
        lambda *_args, **_kwargs: {"recent_avg": 55},
    )
    monkeypatch.setattr(
        detector,
        "corroborate_serpapi_news",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        detector,
        "corroborate_serpapi_organic",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        detector, "corroborate_wikipedia", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(
        detector,
        "corroborate_reddit",
        lambda *_args, **_kwargs: {
            "recent_posts": 6,
            "unique_subreddits": 2,
            "match_confidence": 0.82,
            "ambiguous_match": True,
        },
    )
    monkeypatch.setattr(detector, "_corroborate_kindle", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        detector,
        "corroborate_web_intel",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        detector,
        "corroborate_instagram_for_book",
        lambda *_args, **_kwargs: {
            "status": "empty",
            "summary": {"sample_post_count": 0},
        },
    )
    payload = detector.run_tiktok_book_corroboration(
        "Skybound",
        "N. Ray",
        include_instagram=True,
    )

    assert payload["corroboration"] == {"google_trends": {"recent_avg": 55}}
    assert payload["source_statuses"] == {
        "google_trends": {"status": "matched"},
        "serpapi_news": {"status": "empty"},
        "serpapi_organic": {"status": "empty"},
        "wikipedia": {"status": "empty"},
        "reddit": {"status": "filtered_ambiguous"},
        "kindle": {"status": "empty"},
        "web_intel": {"status": "empty"},
        "instagram": {"status": "empty"},
    }
