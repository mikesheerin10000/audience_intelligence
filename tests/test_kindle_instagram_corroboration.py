import json
import sys
from datetime import datetime, timedelta, timezone
from itertools import chain, repeat
from types import SimpleNamespace

from fastapi.testclient import TestClient

from api.app import app
from api.routes import alerts as alerts_route
from api.routes.kindle import books as kindle_books_route
from api.services import kindle_books, kindle_categories
from config import settings
from engine import bsr_detector, corroboration

client = TestClient(app)


def test_normalize_book_categories_resolves_duplicate_labels_and_hides_unmapped(
    monkeypatch,
):
    raw_categories = [
        {
            "category_id": 101,
            "amazon_node_id": "13354",
            "category_name": "Contemporary",
            "category_path": "Kindle Store > Contemporary",
            "parent_path": None,
            "data_points": 2,
            "timeline": [
                {"snapshot_date": "2026-03-01", "bsr": 120, "price": 4.99},
                {"snapshot_date": "2026-03-02", "bsr": 110, "price": 4.99},
            ],
        },
        {
            "category_id": 102,
            "amazon_node_id": "7259437011",
            "category_name": "Contemporary",
            "category_path": "Kindle Store > Contemporary",
            "parent_path": None,
            "data_points": 2,
            "timeline": [
                {"snapshot_date": "2026-03-01", "bsr": 5800, "price": 4.99},
                {"snapshot_date": "2026-03-02", "bsr": 5600, "price": 4.99},
            ],
        },
        {
            "category_id": 103,
            "amazon_node_id": "8917424011",
            "category_name": "cat_8917424011",
            "category_path": "Kindle Store > cat_8917424011",
            "parent_path": None,
            "data_points": 1,
            "timeline": [
                {"snapshot_date": "2026-03-02", "bsr": 200, "price": 4.99},
            ],
        },
    ]

    context = {
        "13354": {
            "display_name": "Contemporary Romance",
            "category_path": "Books > Romance > Contemporary Romance",
            "parent_path": "Books > Romance",
            "is_noise": False,
            "resolved": True,
        },
        "7259437011": {
            "display_name": "Contemporary Christian Romance",
            "category_path": (
                "Books > Religion & Spirituality > Christian Books & Bibles > "
                "Christian Literature & Fiction > Christian Romance > "
                "Contemporary Christian Romance"
            ),
            "parent_path": (
                "Books > Religion & Spirituality > Christian Books & Bibles > "
                "Christian Literature & Fiction > Christian Romance"
            ),
            "is_noise": False,
            "resolved": True,
        },
        "8917424011": {
            "display_name": None,
            "category_path": None,
            "parent_path": None,
            "is_noise": False,
            "resolved": False,
        },
    }

    monkeypatch.setattr(
        kindle_categories,
        "_get_keepa_category_context",
        lambda amazon_node_id, deadline=None: context.get(str(amazon_node_id)),
    )

    normalized = kindle_categories._normalize_book_categories(raw_categories)

    assert sorted(c["category_name"] for c in normalized["categories"]) == [
        "Contemporary Christian Romance",
        "Contemporary Romance",
    ]
    raw_by_id = {c["category_id"]: c for c in normalized["raw_categories"]}
    assert raw_by_id[102]["resolved_name"] == "Contemporary Christian Romance"
    assert raw_by_id[102]["visible_in_default"] is True
    assert raw_by_id[102]["note"] == (
        "Amazon labels this category inconsistently, so we show the more "
        "specific category name here."
    )
    assert raw_by_id[103]["category_name"] == "cat_8917424011"
    assert raw_by_id[103]["visible_in_default"] is False
    assert "could not be resolved" in raw_by_id[103]["note"]
    assert normalized["category_note"] == kindle_categories.CATEGORY_CLEANUP_NOTE


def test_normalize_book_categories_caps_keepa_resolution_budget(monkeypatch):
    raw_categories = [
        {
            "category_id": 201,
            "amazon_node_id": "111",
            "category_name": "cat_111",
            "category_path": "Kindle Store > cat_111",
            "parent_path": None,
            "data_points": 1,
            "timeline": [
                {"snapshot_date": "2026-03-01", "bsr": 120, "price": 4.99},
            ],
        },
        {
            "category_id": 202,
            "amazon_node_id": "222",
            "category_name": "cat_222",
            "category_path": "Kindle Store > cat_222",
            "parent_path": None,
            "data_points": 1,
            "timeline": [
                {"snapshot_date": "2026-03-01", "bsr": 220, "price": 4.99},
            ],
        },
    ]
    monotonic_values = chain([0.0, 0.2, 0.3], repeat(1.2))
    keepa_calls = []

    def fake_monotonic():
        return next(monotonic_values)

    def fake_keepa_json(endpoint, params, timeout=0):
        keepa_calls.append((endpoint, params["category"], timeout))
        category_id = str(params["category"])
        return {
            "categories": {
                category_id: {
                    "name": f"Resolved {category_id}",
                    "contextFreeName": f"Resolved {category_id}",
                    "parent": 0,
                }
            }
        }

    monkeypatch.setattr(
        kindle_categories, "_category_context_monotonic", fake_monotonic
    )
    monkeypatch.setattr(
        kindle_categories, "KEEPA_CATEGORY_CONTEXT_TOTAL_TIMEOUT_SECONDS", 1.0
    )
    monkeypatch.setattr(kindle_categories, "_keepa_json", fake_keepa_json)
    monkeypatch.setattr(
        kindle_categories, "_get_cached_keepa_category_context", lambda _: None
    )
    monkeypatch.setattr(
        kindle_categories,
        "_set_cached_keepa_category_context",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(settings, "KEEPA_API_KEY", "test-keepa")

    normalized = kindle_categories._normalize_book_categories(raw_categories)

    assert [call[1] for call in keepa_calls] == ["111"]
    raw_by_id = {
        category["category_id"]: category for category in normalized["raw_categories"]
    }
    assert raw_by_id[201]["resolved_name"] == "Resolved 111"
    assert raw_by_id[202]["visible_in_default"] is False
    assert "could not be resolved" in raw_by_id[202]["note"]


def test_get_keepa_category_context_logs_budget_exhaustion(caplog, monkeypatch):
    caplog.set_level("DEBUG", logger=kindle_categories.logger.name)

    monkeypatch.setattr(kindle_categories, "_category_context_monotonic", lambda: 5.0)
    monkeypatch.setattr(
        kindle_categories, "_get_cached_keepa_category_context", lambda _: None
    )
    monkeypatch.setattr(
        kindle_categories,
        "_set_cached_keepa_category_context",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        kindle_categories,
        "_keepa_json",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("Keepa should not be called after the budget is exhausted")
        ),
    )
    monkeypatch.setattr(settings, "KEEPA_API_KEY", "test-keepa")

    payload = kindle_categories._get_keepa_category_context("12345", deadline=5.0)

    assert payload["amazon_node_id"] == "12345"
    assert payload["resolved"] is False
    assert "request budget is exhausted" in caplog.text


def test_build_normalized_category_prefers_primary_node_on_overlapping_dates():
    normalized = kindle_categories._build_normalized_category(
        "Romance",
        [
            {
                "category_id": 301,
                "amazon_node_id": "alpha",
                "category_name": "Romance",
                "data_points": 3,
                "timeline": [
                    {"snapshot_date": "2026-03-01", "bsr": 100, "price": 4.99},
                    {"snapshot_date": "2026-03-02", "bsr": 90, "price": 4.99},
                ],
                "note": None,
            },
            {
                "category_id": 302,
                "amazon_node_id": "beta",
                "category_name": "Romance",
                "data_points": 1,
                "timeline": [
                    {"snapshot_date": "2026-03-02", "bsr": 5000, "price": 2.99},
                    {"snapshot_date": "2026-03-03", "bsr": 80, "price": 2.99},
                ],
                "note": None,
            },
        ],
    )

    assert normalized["timeline"] == [
        {"snapshot_date": "2026-03-01", "bsr": 100, "price": 4.99},
        {"snapshot_date": "2026-03-02", "bsr": 90, "price": 4.99},
        {"snapshot_date": "2026-03-03", "bsr": 80, "price": 2.99},
    ]
    assert "Overlapping dates keep the primary node" in normalized["note"]


def test_build_normalized_category_skips_missing_ids():
    normalized = kindle_categories._build_normalized_category(
        "Romance",
        [
            {
                "category_id": "401",
                "amazon_node_id": "12345",
                "category_name": "Romance",
                "data_points": 2,
                "timeline": [
                    {"snapshot_date": "2026-03-01", "bsr": 100, "price": 4.99},
                ],
                "note": None,
            },
            {
                "category_id": None,
                "amazon_node_id": None,
                "category_name": "Romance",
                "data_points": 1,
                "timeline": [
                    {"snapshot_date": "2026-03-02", "bsr": 120, "price": 4.99},
                ],
                "note": None,
            },
        ],
    )

    assert normalized["source_category_ids"] == [401]
    assert normalized["source_node_ids"] == ["12345"]


def test_build_book_summary_includes_normalized_and_raw_categories(monkeypatch):
    raw_categories = [
        {
            "category_id": 101,
            "amazon_node_id": "13354",
            "category_name": "Contemporary",
            "category_path": "Kindle Store > Contemporary",
            "parent_path": None,
            "data_points": 2,
            "timeline": [
                {"snapshot_date": "2026-03-01", "bsr": 120, "price": 4.99},
                {"snapshot_date": "2026-03-02", "bsr": 110, "price": 4.99},
            ],
        }
    ]

    def fake_query(sql, params=None):
        if "FROM kindle_book" in sql:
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
                }
            ]
        if "MAX(snapshot_date)" in sql:
            return [{"latest_snapshot": datetime(2026, 3, 14).date()}]
        if "FROM discovery_alert" in sql:
            return []
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(kindle_books, "_safe_query", fake_query)
    monkeypatch.setattr(
        kindle_books, "_book_categories_with_timeline", lambda book_id: raw_categories
    )
    monkeypatch.setattr(kindle_books, "_get_cached_corroboration", lambda asin: None)
    monkeypatch.setattr(
        kindle_books,
        "_normalize_book_categories",
        lambda categories: {
            "categories": [
                {
                    "category_id": 101,
                    "category_name": "Contemporary Romance",
                    "data_points": 2,
                    "timeline": raw_categories[0]["timeline"],
                    "note": "Resolved from raw Amazon node Contemporary.",
                    "source_category_ids": [101],
                    "source_node_ids": ["13354"],
                }
            ],
            "raw_categories": [
                {
                    "category_id": 101,
                    "amazon_node_id": "13354",
                    "category_name": "Contemporary",
                    "resolved_name": "Contemporary Romance",
                    "visible_in_default": True,
                    "data_points": 2,
                    "timeline": raw_categories[0]["timeline"],
                    "note": (
                        "Amazon labels this category inconsistently, so we show "
                        "the more specific category name here."
                    ),
                }
            ],
            "category_note": kindle_categories.CATEGORY_CLEANUP_NOTE,
        },
    )

    summary = kindle_books._build_book_summary("B000TEST")

    assert summary is not None
    assert summary["categories"][0]["category_name"] == "Contemporary Romance"
    assert summary["raw_categories"][0]["category_name"] == "Contemporary"
    assert summary["category_note"] == kindle_categories.CATEGORY_CLEANUP_NOTE
    assert summary["latest_snapshot"] == "2026-03-14"


def test_build_book_summary_prefers_alert_corroboration_over_stale_cache(monkeypatch):
    alert_corroboration = {
        "tiktok": {
            "recent_posts": 19,
            "total_views": 1_375_403,
            "unique_creators": 19,
            "top_posts": [
                {
                    "id": "7615051413470727444",
                    "author": "archivedbyemmy",
                    "desc": "Example post",
                    "views": 672772,
                    "likes": 195739,
                }
            ],
            "daily_breakdown": [
                {
                    "date": "2026-03-09",
                    "post_count": 6,
                    "total_views": 918964,
                    "top_posts": [
                        {
                            "id": "7615051413470727444",
                            "author": "archivedbyemmy",
                            "desc": "Example post",
                            "views": 672772,
                            "likes": 195739,
                        }
                    ],
                }
            ],
        }
    }
    stale_cached = {
        "tiktok": {
            "recent_posts": 19,
            "total_views": 1_375_403,
            "unique_creators": 19,
        }
    }

    def fake_query(sql, params=None):
        if "FROM kindle_book" in sql:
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
                }
            ]
        if "MAX(snapshot_date)" in sql:
            return [{"latest_snapshot": datetime(2026, 3, 14).date()}]
        if "FROM discovery_alert" in sql:
            return [
                {
                    "id": 42,
                    "status": "new",
                    "topic_id": None,
                    "corroboration": alert_corroboration,
                }
            ]
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(kindle_books, "_safe_query", fake_query)
    monkeypatch.setattr(
        kindle_books, "_book_categories_with_timeline", lambda book_id: []
    )
    monkeypatch.setattr(
        kindle_books,
        "_normalize_book_categories",
        lambda categories: {
            "categories": [],
            "raw_categories": [],
            "category_note": None,
        },
    )
    monkeypatch.setattr(
        kindle_books, "_get_cached_corroboration", lambda asin: stale_cached
    )

    written = {}

    def record_cached(asin, payload):
        written["asin"] = asin
        written["payload"] = payload

    monkeypatch.setattr(kindle_books, "_set_cached_corroboration", record_cached)

    summary = kindle_books._build_book_summary("B000TEST")

    assert summary is not None
    assert summary["corroboration"] == alert_corroboration
    assert (
        summary["corroboration"]["tiktok"]["top_posts"][0]["author"] == "archivedbyemmy"
    )
    assert written == {"asin": "B000TEST", "payload": alert_corroboration}


def test_sanitize_instagram_hashtags_drops_generic_and_dedupes():
    raw = [
        "#FourthWing",
        "fourthwingbook",
        "bookstagram",
        "RebeccaYarros",
        "fourthwing",
        "books",
    ]

    cleaned = bsr_detector._sanitize_instagram_hashtags(raw)

    assert cleaned == ["fourthwing", "fourthwingbook", "rebeccayarros"]


def test_sanitize_instagram_hashtags_caps_to_maximum():
    raw = [f"tag{i}" for i in range(bsr_detector.MAX_INSTAGRAM_HASHTAGS + 3)]

    cleaned = bsr_detector._sanitize_instagram_hashtags(raw)

    assert cleaned == [f"tag{i}" for i in range(bsr_detector.MAX_INSTAGRAM_HASHTAGS)]


def test_build_instagram_corroboration_payload_returns_empty_status():
    payload = bsr_detector._build_instagram_corroboration_payload(
        generated_hashtags=["fourthwing"],
        hashtag_results=[],
        refreshed_at="2026-03-14T12:00:00+00:00",
    )

    assert payload["status"] == "empty"
    assert payload["generated_hashtags"] == ["fourthwing"]
    assert payload["matched_hashtags"] == []
    assert payload["summary"] == {
        "sample_post_count": 0,
        "total_likes": 0,
        "total_comments": 0,
        "unique_creators": 0,
    }
    assert payload["top_posts"] == []
    assert payload["refreshed_at"] == "2026-03-14T12:00:00+00:00"


def test_corroborate_instagram_returns_ready_payload(monkeypatch):
    monkeypatch.setattr(corroboration, "OPENROUTER_API_KEY", "test-openrouter")
    monkeypatch.setattr(corroboration, "ENSEMBLEDATA_API_TOKEN", "test-ensemble")
    monkeypatch.setattr(
        corroboration,
        "_generate_instagram_hashtags",
        lambda title, author: ["fourthwing", "rebeccayarros"],
    )
    monkeypatch.setattr(
        corroboration,
        "_fetch_instagram_hashtag_signal",
        lambda hashtag: {
            "hashtag": hashtag,
            "media_count": 100,
            "sample_posts": [
                {
                    "id": f"{hashtag}-1",
                    "author": hashtag,
                    "caption": "Fourth Wing book discussion by Rebecca Yarros",
                    "likes": 5,
                    "comments": 1,
                }
            ],
        },
    )

    payload = corroboration._corroborate_instagram("Fourth Wing", "Rebecca Yarros")

    assert payload["status"] == "ready"
    assert payload["generated_hashtags"] == ["fourthwing", "rebeccayarros"]
    assert payload["matched_hashtags"] == [
        {"hashtag": "fourthwing", "media_count": 100, "sample_post_count": 1},
        {"hashtag": "rebeccayarros", "media_count": 100, "sample_post_count": 1},
    ]
    assert payload["summary"] == {
        "sample_post_count": 2,
        "total_likes": 10,
        "total_comments": 2,
        "unique_creators": 2,
    }


def test_corroborate_instagram_returns_error_payload_on_exception(monkeypatch):
    monkeypatch.setattr(corroboration, "OPENROUTER_API_KEY", "test-openrouter")
    monkeypatch.setattr(corroboration, "ENSEMBLEDATA_API_TOKEN", "test-ensemble")

    def boom(title, author):
        raise RuntimeError("boom")

    monkeypatch.setattr(corroboration, "_generate_instagram_hashtags", boom)

    payload = corroboration._corroborate_instagram("Fourth Wing", "Rebecca Yarros")

    assert payload["status"] == "error"
    assert payload["error"] == "instagram_corroboration_failed"


def test_corroborate_instagram_uses_keyword_fallback_when_hashtags_unusable(
    monkeypatch,
):
    monkeypatch.setattr(corroboration, "OPENROUTER_API_KEY", None)
    monkeypatch.setattr(corroboration, "ENSEMBLEDATA_API_TOKEN", "test-ensemble")
    monkeypatch.setattr(
        "sources.instagram.fetch_keyword_posts",
        lambda query: (
            []
            if query == "Fourth Wing Rebecca Yarros"
            else [{"user": {"pk": "u1", "username": "reader1"}}]
        ),
    )
    monkeypatch.setattr(
        "sources.instagram.fetch_user_posts",
        lambda user_id, depth=1: [
            {
                "id": f"{user_id}-relevant",
                "taken_at": 1700000000,
                "caption": "Fourth Wing ending discussion",
                "like_count": 8,
                "comment_count": 2,
                "user": {"username": "reader1", "pk": user_id},
            },
            {
                "id": f"{user_id}-noise",
                "taken_at": 1700000100,
                "caption": "Wing mirror cleaning tips",
                "like_count": 99,
                "comment_count": 0,
                "user": {"username": "reader1", "pk": user_id},
            },
        ],
    )

    payload = corroboration._corroborate_instagram("Fourth Wing", "Rebecca Yarros")

    assert payload["status"] == "ready"
    assert payload["generated_hashtags"] == []
    assert payload["summary"]["sample_post_count"] == 1
    assert payload["matched_query"] == "Fourth Wing"


def test_corroborate_instagram_falls_back_when_hashtag_posts_are_noisy(monkeypatch):
    monkeypatch.setattr(corroboration, "OPENROUTER_API_KEY", "test-openrouter")
    monkeypatch.setattr(corroboration, "ENSEMBLEDATA_API_TOKEN", "test-ensemble")
    monkeypatch.setattr(
        corroboration,
        "_generate_instagram_hashtags",
        lambda title, author: ["fourthwing"],
    )
    monkeypatch.setattr(
        corroboration,
        "_fetch_instagram_hashtag_signal",
        lambda hashtag: {
            "hashtag": hashtag,
            "media_count": 100,
            "sample_posts": [
                {
                    "id": "noise-1",
                    "author": "homehackz",
                    "caption": "Fourth floor wing renovation hacks",
                    "likes": 300,
                    "comments": 20,
                }
            ],
        },
    )
    monkeypatch.setattr(
        "sources.instagram.fetch_keyword_posts",
        lambda query: (
            []
            if query == "Fourth Wing Rebecca Yarros"
            else [{"user": {"pk": "u2", "username": "reader2"}}]
        ),
    )
    monkeypatch.setattr(
        "sources.instagram.fetch_user_posts",
        lambda user_id, depth=1: [
            {
                "id": f"{user_id}-good",
                "taken_at": 1700000200,
                "caption": "Fourth Wing book review and ending thoughts",
                "like_count": 12,
                "comment_count": 3,
                "user": {"username": "reader2", "pk": user_id},
            }
        ],
    )

    payload = corroboration._corroborate_instagram("Fourth Wing", "Rebecca Yarros")

    assert payload["status"] == "ready"
    assert payload["generated_hashtags"] == []
    assert payload["summary"]["sample_post_count"] == 1
    assert payload["matched_query"] == "Fourth Wing"


def test_generate_instagram_hashtags_uses_shared_openrouter_helper(monkeypatch):
    monkeypatch.setattr(corroboration, "OPENROUTER_API_KEY", "test-openrouter")
    captured = {}

    def fake_openai(*args, **kwargs):
        del args, kwargs
        raise AssertionError("OpenAI client should not be constructed directly")

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=fake_openai))

    def fake_call_openrouter(model, max_tokens, messages):
        captured["model"] = model
        captured["max_tokens"] = max_tokens
        captured["messages"] = messages
        return '{"hashtags":["FourthWing", "bookstagram", "FourthWing"]}'

    monkeypatch.setattr(corroboration, "_call_openrouter", fake_call_openrouter)

    hashtags = corroboration._generate_instagram_hashtags(
        "Fourth Wing", "Rebecca Yarros"
    )

    assert hashtags == ["fourthwing"]
    assert captured["model"] == corroboration.LLM_MODEL
    assert captured["max_tokens"] == 256
    assert captured["messages"][0]["content"] == corroboration._INSTAGRAM_HASHTAG_PROMPT


def test_corroborate_instagram_for_book_reuses_recent_payload_without_force(
    monkeypatch,
):
    now = datetime(2026, 3, 14, 12, 0, tzinfo=timezone.utc)
    recent_payload = {
        "status": "ready",
        "generated_hashtags": ["fourthwing"],
        "matched_hashtags": [],
        "summary": {
            "sample_post_count": 0,
            "total_likes": 0,
            "total_comments": 0,
            "unique_creators": 0,
        },
        "top_posts": [],
        "refreshed_at": now.isoformat(),
        "source_api": "ensembledata_instagram_search",
    }

    monkeypatch.setattr(corroboration, "_instagram_utcnow", lambda: now)

    def should_not_run(title, author):
        raise AssertionError("cooldown should reuse the existing payload")

    monkeypatch.setattr(corroboration, "_corroborate_instagram", should_not_run)

    payload = corroboration.corroborate_instagram_for_book(
        "B000TEST",
        "Fourth Wing",
        "Rebecca Yarros",
        existing_instagram=recent_payload,
    )

    assert payload == recent_payload


def test_corroborate_instagram_for_book_force_bypasses_recent_payload(monkeypatch):
    now = datetime(2026, 3, 14, 12, 0, tzinfo=timezone.utc)
    recent_payload = {
        "status": "ready",
        "generated_hashtags": ["fourthwing"],
        "matched_hashtags": [],
        "summary": {
            "sample_post_count": 0,
            "total_likes": 0,
            "total_comments": 0,
            "unique_creators": 0,
        },
        "top_posts": [],
        "refreshed_at": now.isoformat(),
        "source_api": "ensembledata_instagram_search",
    }

    monkeypatch.setattr(corroboration, "_instagram_utcnow", lambda: now)
    monkeypatch.setattr(
        corroboration,
        "_corroborate_instagram",
        lambda title, author: {
            "status": "ready",
            "generated_hashtags": ["fresh"],
            "matched_hashtags": [],
            "summary": {
                "sample_post_count": 0,
                "total_likes": 0,
                "total_comments": 0,
                "unique_creators": 0,
            },
            "top_posts": [],
            "refreshed_at": "2026-03-14T12:05:00+00:00",
            "source_api": "ensembledata_instagram_search",
        },
    )

    payload = corroboration.corroborate_instagram_for_book(
        "B000TEST",
        "Fourth Wing",
        "Rebecca Yarros",
        force=True,
        existing_instagram=recent_payload,
    )

    assert payload["generated_hashtags"] == ["fresh"]


def test_corroborate_spike_skips_instagram_payload_by_default(monkeypatch):
    monkeypatch.setattr(
        corroboration, "corroborate_google_trends", lambda title, author: None
    )
    monkeypatch.setattr(
        corroboration, "corroborate_wikipedia", lambda title, author=None: None
    )
    monkeypatch.setattr(
        corroboration, "corroborate_reddit", lambda title, author=None: None
    )
    monkeypatch.setattr(
        corroboration, "_corroborate_tiktok", lambda title, author=None: None
    )
    calls = {"instagram": 0}
    monkeypatch.setattr(
        corroboration,
        "corroborate_instagram_for_book",
        lambda *_args, **_kwargs: (
            calls.__setitem__("instagram", calls["instagram"] + 1)
            or {
                "status": "ready",
                "generated_hashtags": ["fourthwing"],
                "matched_hashtags": [],
                "summary": {
                    "sample_post_count": 0,
                    "total_likes": 0,
                    "total_comments": 0,
                    "unique_creators": 0,
                },
                "top_posts": [],
                "refreshed_at": "2026-03-14T12:00:00+00:00",
                "source_api": "ensembledata_instagram_search",
            }
        ),
    )

    payload = corroboration.corroborate_spike(
        "B000TEST", "Fourth Wing", "Rebecca Yarros"
    )

    assert calls["instagram"] == 0
    assert "instagram" not in payload


def test_corroborate_spike_skips_instagram_payload_when_disabled_explicitly(
    monkeypatch,
):
    monkeypatch.setattr(
        corroboration, "corroborate_google_trends", lambda title, author: None
    )
    monkeypatch.setattr(
        corroboration, "corroborate_wikipedia", lambda title, author=None: None
    )
    monkeypatch.setattr(
        corroboration, "corroborate_reddit", lambda title, author=None: None
    )
    monkeypatch.setattr(
        corroboration, "_corroborate_tiktok", lambda title, author=None: None
    )
    calls = {"instagram": 0}
    monkeypatch.setattr(
        corroboration,
        "corroborate_instagram_for_book",
        lambda *_args, **_kwargs: (
            calls.__setitem__("instagram", calls["instagram"] + 1)
            or {"status": "ready"}
        ),
    )

    payload = corroboration.corroborate_spike(
        "B000TEST",
        "Fourth Wing",
        "Rebecca Yarros",
        include_instagram=False,
    )

    assert calls["instagram"] == 0
    assert "instagram" not in payload


def test_corroborate_spike_can_include_instagram_payload_when_enabled(monkeypatch):
    monkeypatch.setattr(
        corroboration, "corroborate_google_trends", lambda title, author: None
    )
    monkeypatch.setattr(
        corroboration, "corroborate_wikipedia", lambda title, author=None: None
    )
    monkeypatch.setattr(
        corroboration, "corroborate_reddit", lambda title, author=None: None
    )
    monkeypatch.setattr(
        corroboration, "_corroborate_tiktok", lambda title, author=None: None
    )
    monkeypatch.setattr(
        corroboration,
        "_corroborate_instagram",
        lambda title, author: {
            "status": "ready",
            "generated_hashtags": ["fourthwing"],
            "matched_hashtags": [],
            "summary": {
                "sample_post_count": 0,
                "total_likes": 0,
                "total_comments": 0,
                "unique_creators": 0,
            },
            "top_posts": [],
            "refreshed_at": "2026-03-14T12:00:00+00:00",
            "source_api": "ensembledata_instagram_search",
        },
    )

    payload = corroboration.corroborate_spike(
        "B000TEST",
        "Fourth Wing",
        "Rebecca Yarros",
        include_instagram=True,
    )

    assert payload["instagram"]["status"] == "ready"
    assert payload["instagram"]["generated_hashtags"] == ["fourthwing"]


def test_corroborate_spike_includes_web_intel_in_automatic_results(monkeypatch):
    monkeypatch.setattr(
        corroboration, "corroborate_google_trends", lambda title, author: None
    )
    monkeypatch.setattr(
        corroboration, "corroborate_serpapi_news", lambda title, author=None: None
    )
    monkeypatch.setattr(
        corroboration, "corroborate_serpapi_organic", lambda title, author=None: None
    )
    monkeypatch.setattr(
        corroboration, "corroborate_wikipedia", lambda title, author=None: None
    )
    monkeypatch.setattr(
        corroboration, "corroborate_reddit", lambda title, author=None: None
    )
    monkeypatch.setattr(
        corroboration, "_corroborate_tiktok", lambda title, author=None: None
    )
    monkeypatch.setattr(
        corroboration,
        "corroborate_web_intel",
        lambda title, author=None: {
            "buzz_summary": "A small but intense fandom is driving repeat discussion.",
            "signal_strength": "moderate",
        },
    )
    captured = {}
    monkeypatch.setattr(
        corroboration,
        "_generate_ai_digest",
        lambda title, author, results: (
            captured.setdefault("results", dict(results)),
            "Niche-but-potent fandom signal.",
        )[-1],
    )

    payload = corroboration.corroborate_spike(
        "B000TEST", "Fourth Wing", "Rebecca Yarros"
    )

    assert payload["web_intel"]["signal_strength"] == "moderate"
    assert captured["results"]["web_intel"]["buzz_summary"].startswith(
        "A small but intense fandom"
    )
    assert payload["ai_digest"]["summary"] == "Niche-but-potent fandom signal."


def test_generate_ai_digest_prompt_mentions_niche_fandom_hyperserve(monkeypatch):
    monkeypatch.setattr(corroboration, "OPENROUTER_API_KEY", "test-openrouter")
    captured = {}

    class _FakeChatCompletions:
        def create(self, model, max_tokens, messages):
            captured["model"] = model
            captured["max_tokens"] = max_tokens
            captured["messages"] = messages
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="Concise AI brief.")
                    )
                ]
            )

    class _FakeOpenAI:
        def __init__(self, *args, **kwargs):
            del args, kwargs
            self.chat = SimpleNamespace(completions=_FakeChatCompletions())

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=_FakeOpenAI))

    digest = corroboration._generate_ai_digest(
        "Fourth Wing",
        "Rebecca Yarros",
        {
            "reddit": {"recent_posts": 12, "unique_subreddits": 4},
            "web_intel": {
                "buzz_summary": "Reader theorizing is concentrated but intense.",
                "signal_strength": "moderate",
            },
        },
    )

    assert digest == "Concise AI brief."
    prompt = captured["messages"][0]["content"]
    assert "niche but highly committed fandom" in prompt
    assert "hyperserved by an adaptation" in prompt


def test_refresh_instagram_endpoint_updates_corroboration(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        kindle_books_route,
        "_build_book_summary",
        lambda asin: {
            "book": {
                "asin": asin,
                "title": "Fourth Wing",
                "author": "Rebecca Yarros",
            },
            "categories": [],
            "corroboration": {"reddit": {"recent_posts": 2}},
            "alert": {"id": 42, "status": "new", "topic_id": None},
            "latest_snapshot": "2026-03-14",
        },
    )
    monkeypatch.setattr(
        kindle_books_route,
        "_set_cached_corroboration",
        lambda asin, payload: captured.setdefault("cache", (asin, payload)),
    )
    monkeypatch.setattr(
        kindle_books_route,
        "_persist_instagram_corroboration",
        lambda asin, instagram_payload, current_corroboration=None: captured.setdefault(
            "persist", (asin, instagram_payload, current_corroboration)
        ),
    )
    monkeypatch.setattr(
        bsr_detector,
        "corroborate_instagram_for_book",
        lambda asin, title, author, force=False, existing_instagram=None: (
            captured.setdefault(
                "refresh_call",
                {
                    "asin": asin,
                    "title": title,
                    "author": author,
                    "force": force,
                    "existing_instagram": existing_instagram,
                },
            )
            and {
                "status": "ready",
                "generated_hashtags": ["fourthwing"],
                "matched_hashtags": [],
                "summary": {
                    "sample_post_count": 0,
                    "total_likes": 0,
                    "total_comments": 0,
                    "unique_creators": 0,
                },
                "top_posts": [],
                "refreshed_at": "2026-03-14T12:00:00+00:00",
                "source_api": "ensembledata_instagram_search",
            }
        ),
    )

    response = client.post("/api/kindle/book/B000TEST/instagram/refresh")

    assert response.status_code == 200
    body = response.json()
    assert body["instagram"]["status"] == "ready"
    assert body["corroboration"]["instagram"]["generated_hashtags"] == ["fourthwing"]
    assert body["corroboration"]["reddit"] == {"recent_posts": 2}
    assert captured["cache"][0] == "B000TEST"
    assert captured["persist"][0] == "B000TEST"
    assert captured["refresh_call"]["force"] is False
    assert captured["refresh_call"]["existing_instagram"] is None


def test_refresh_instagram_endpoint_passes_existing_payload_when_present(monkeypatch):
    captured = {}
    recent_payload = {
        "status": "ready",
        "generated_hashtags": ["fourthwing"],
        "matched_hashtags": [],
        "summary": {
            "sample_post_count": 0,
            "total_likes": 0,
            "total_comments": 0,
            "unique_creators": 0,
        },
        "top_posts": [],
        "refreshed_at": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
        "source_api": "ensembledata_instagram_search",
    }

    monkeypatch.setattr(
        kindle_books_route,
        "_build_book_summary",
        lambda asin: {
            "book": {
                "asin": asin,
                "title": "Fourth Wing",
                "author": "Rebecca Yarros",
            },
            "categories": [],
            "corroboration": {"instagram": recent_payload},
            "alert": {"id": 42, "status": "new", "topic_id": None},
            "latest_snapshot": "2026-03-14",
        },
    )
    monkeypatch.setattr(
        kindle_books_route, "_set_cached_corroboration", lambda asin, payload: None
    )
    monkeypatch.setattr(
        kindle_books_route,
        "_persist_instagram_corroboration",
        lambda asin, instagram_payload, current_corroboration=None: None,
    )
    monkeypatch.setattr(
        bsr_detector,
        "corroborate_instagram_for_book",
        lambda asin, title, author, force=False, existing_instagram=None: (
            captured.setdefault("force", force),
            captured.setdefault("existing_instagram", existing_instagram),
            existing_instagram,
        )[-1],
    )

    response = client.post("/api/kindle/book/B000TEST/instagram/refresh")

    assert response.status_code == 200
    assert captured["force"] is False
    assert captured["existing_instagram"] == recent_payload
    assert response.json()["instagram"] == recent_payload


def test_refresh_instagram_endpoint_passes_force_query(monkeypatch):
    captured = {}
    recent_payload = {
        "status": "ready",
        "generated_hashtags": ["fourthwing"],
        "matched_hashtags": [],
        "summary": {
            "sample_post_count": 0,
            "total_likes": 0,
            "total_comments": 0,
            "unique_creators": 0,
        },
        "top_posts": [],
        "refreshed_at": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
        "source_api": "ensembledata_instagram_search",
    }

    monkeypatch.setattr(
        kindle_books_route,
        "_build_book_summary",
        lambda asin: {
            "book": {
                "asin": asin,
                "title": "Fourth Wing",
                "author": "Rebecca Yarros",
            },
            "categories": [],
            "corroboration": {"instagram": recent_payload},
            "alert": {"id": 42, "status": "new", "topic_id": None},
            "latest_snapshot": "2026-03-14",
        },
    )
    monkeypatch.setattr(
        kindle_books_route, "_set_cached_corroboration", lambda asin, payload: None
    )
    monkeypatch.setattr(
        kindle_books_route,
        "_persist_instagram_corroboration",
        lambda asin, instagram_payload, current_corroboration=None: None,
    )
    monkeypatch.setattr(
        bsr_detector,
        "corroborate_instagram_for_book",
        lambda asin, title, author, force=False, existing_instagram=None: (
            captured.setdefault("force", force),
            captured.setdefault("existing_instagram", existing_instagram),
            {
                "status": "ready",
                "generated_hashtags": ["fresh"],
                "matched_hashtags": [],
                "summary": {
                    "sample_post_count": 0,
                    "total_likes": 0,
                    "total_comments": 0,
                    "unique_creators": 0,
                },
                "top_posts": [],
                "refreshed_at": "2026-03-14T12:05:00+00:00",
                "source_api": "ensembledata_instagram_search",
            },
        )[-1],
    )

    response = client.post("/api/kindle/book/B000TEST/instagram/refresh?force=true")

    assert response.status_code == 200
    assert captured["force"] is True
    assert captured["existing_instagram"] == recent_payload
    assert response.json()["instagram"]["generated_hashtags"] == ["fresh"]


def test_refresh_alert_corroboration_rejects_non_kindle_alert(monkeypatch):
    monkeypatch.setattr(
        alerts_route,
        "_safe_query",
        lambda sql, params=None: [
            {
                "id": 42,
                "source": "tiktok_book",
                "source_ref": {"group_id": 123},
                "subject_title": "Fourth Wing",
                "subject_author": "Rebecca Yarros",
            }
        ],
    )

    response = client.post("/api/alerts/42/refresh-corroboration")

    assert response.status_code == 400
    assert (
        response.json()["detail"]
        == "Corroboration refresh is only supported for Kindle alerts"
    )


def test_refresh_alert_corroboration_refreshes_kindle_sources_and_retriages(
    monkeypatch,
):
    captured = {"queries": []}
    initial_row = {
        "id": 42,
        "source": "kindle",
        "source_ref": {"asin": "B000TEST"},
        "subject_title": "Fourth Wing",
        "subject_author": "Rebecca Yarros",
        "spike_metric": "bsr",
        "current_value": 120,
        "avg_7d": 240,
        "avg_30d": 480,
        "improvement": 0.5,
        "details": {"is_likely_promo": False},
        "corroboration": {"reddit": {"recent_posts": 2}},
        "triage_status": "pending",
        "status": "new",
    }
    updated_row = {
        **initial_row,
        "corroboration": {
            "reddit": {"recent_posts": 4},
            "instagram": {"status": "ready", "generated_hashtags": ["fourthwing"]},
        },
        "corroboration_score": 61.0,
        "triage_status": "high",
        "triage_reasons": ["Instagram corroboration increased confidence"],
        "triage_source_scores": {"instagram": 9.0},
    }

    def fake_safe_query(sql, params=None):
        captured["queries"].append((sql, params))
        if "WHERE id = %s" not in sql:
            raise AssertionError(f"Unexpected query: {sql}")
        if len(captured["queries"]) == 1:
            return [initial_row]
        return [updated_row]

    monkeypatch.setattr(alerts_route, "_safe_query", fake_safe_query)
    monkeypatch.setattr(
        alerts_route,
        "_refresh_kindle_alert_corroboration",
        lambda asin, title, author, include_instagram=False: (
            captured.setdefault(
                "refresh_call",
                {
                    "asin": asin,
                    "title": title,
                    "author": author,
                    "include_instagram": include_instagram,
                },
            )
            and {
                "reddit": {"recent_posts": 4},
                "instagram": {
                    "status": "ready",
                    "generated_hashtags": ["fourthwing"],
                },
            }
        ),
        raising=False,
    )
    monkeypatch.setattr(
        alerts_route,
        "_build_alert_origin_payload",
        lambda row: (
            captured.__setitem__("origin_row", row),
            {"origin": "payload"},
        )[-1],
        raising=False,
    )
    monkeypatch.setattr(
        alerts_route,
        "_triage_alert_with_persisted_corroboration",
        lambda alert_id, corroboration, spike_source, origin: captured.setdefault(
            "triage_call",
            {
                "alert_id": alert_id,
                "corroboration": corroboration,
                "spike_source": spike_source,
                "origin": origin,
            },
        ),
        raising=False,
    )
    monkeypatch.setattr(
        alerts_route,
        "_set_cached_corroboration",
        lambda asin, payload: captured.setdefault("cache", (asin, payload)),
        raising=False,
    )

    response = client.post("/api/alerts/42/refresh-corroboration")

    assert response.status_code == 200
    assert response.json()["triage_status"] == "high"
    assert response.json()["corroboration"]["instagram"]["status"] == "ready"
    assert captured["refresh_call"] == {
        "asin": "B000TEST",
        "title": "Fourth Wing",
        "author": "Rebecca Yarros",
        "include_instagram": False,
    }
    assert captured["triage_call"] == {
        "alert_id": 42,
        "corroboration": {
            "reddit": {"recent_posts": 4},
            "instagram": {
                "status": "ready",
                "generated_hashtags": ["fourthwing"],
            },
        },
        "spike_source": "kindle",
        "origin": {"origin": "payload"},
    }
    assert captured["cache"] == (
        "B000TEST",
        {
            "reddit": {"recent_posts": 4},
            "instagram": {
                "status": "ready",
                "generated_hashtags": ["fourthwing"],
            },
        },
    )


def test_refresh_alert_instagram_merges_payload_and_retriages(monkeypatch):
    captured = {"queries": []}
    initial_row = {
        "id": 42,
        "source": "kindle",
        "source_ref": {"asin": "B000TEST"},
        "subject_title": "Fourth Wing",
        "subject_author": "Rebecca Yarros",
        "spike_metric": "bsr",
        "current_value": 120,
        "avg_7d": 240,
        "avg_30d": 480,
        "improvement": 0.5,
        "details": {"is_likely_promo": False},
        "corroboration": {"reddit": {"recent_posts": 2}},
        "triage_status": "pending",
        "status": "new",
    }
    updated_row = {
        **initial_row,
        "corroboration": {
            "reddit": {"recent_posts": 2},
            "instagram": {"status": "ready", "generated_hashtags": ["fourthwing"]},
        },
        "corroboration_score": 54.0,
        "triage_status": "medium",
        "triage_reasons": ["Instagram corroboration improved the score"],
        "triage_source_scores": {"instagram": 6.0},
    }

    def fake_safe_query(sql, params=None):
        captured["queries"].append((sql, params))
        if "WHERE id = %s" not in sql:
            raise AssertionError(f"Unexpected query: {sql}")
        if len(captured["queries"]) == 1:
            return [initial_row]
        return [updated_row]

    monkeypatch.setattr(alerts_route, "_safe_query", fake_safe_query)
    monkeypatch.setattr(
        alerts_route,
        "_refresh_kindle_alert_instagram",
        lambda asin, title, author, existing_instagram=None, force=False: (
            captured.setdefault(
                "instagram_call",
                {
                    "asin": asin,
                    "title": title,
                    "author": author,
                    "existing_instagram": existing_instagram,
                    "force": force,
                },
            )
            and {
                "status": "ready",
                "generated_hashtags": ["fourthwing"],
            }
        ),
        raising=False,
    )
    monkeypatch.setattr(
        alerts_route,
        "_build_alert_origin_payload",
        lambda row: {"origin": "payload"},
        raising=False,
    )
    monkeypatch.setattr(
        alerts_route,
        "_triage_alert_with_persisted_corroboration",
        lambda alert_id, corroboration, spike_source, origin: captured.setdefault(
            "triage_call",
            {
                "alert_id": alert_id,
                "corroboration": corroboration,
                "spike_source": spike_source,
                "origin": origin,
            },
        ),
        raising=False,
    )
    monkeypatch.setattr(
        alerts_route,
        "_set_cached_corroboration",
        lambda asin, payload: captured.setdefault("cache", (asin, payload)),
        raising=False,
    )

    response = client.post("/api/alerts/42/refresh-instagram")

    assert response.status_code == 200
    assert response.json()["corroboration"]["instagram"]["status"] == "ready"
    assert captured["instagram_call"] == {
        "asin": "B000TEST",
        "title": "Fourth Wing",
        "author": "Rebecca Yarros",
        "existing_instagram": None,
        "force": False,
    }
    assert captured["triage_call"] == {
        "alert_id": 42,
        "corroboration": {
            "reddit": {"recent_posts": 2},
            "instagram": {
                "status": "ready",
                "generated_hashtags": ["fourthwing"],
            },
        },
        "spike_source": "kindle",
        "origin": {"origin": "payload"},
    }
    assert captured["cache"] == (
        "B000TEST",
        {
            "reddit": {"recent_posts": 2},
            "instagram": {
                "status": "ready",
                "generated_hashtags": ["fourthwing"],
            },
        },
    )


def test_refresh_alert_instagram_normalizes_string_corroboration_in_response(
    monkeypatch,
):
    initial_row = {
        "id": 42,
        "source": "kindle",
        "source_ref": {"asin": "B000TEST"},
        "subject_title": "Fourth Wing",
        "subject_author": "Rebecca Yarros",
        "spike_metric": "bsr",
        "current_value": 120,
        "avg_7d": 240,
        "avg_30d": 480,
        "improvement": 0.5,
        "details": {"is_likely_promo": False},
        "corroboration": {"reddit": {"recent_posts": 2}},
        "triage_status": "pending",
        "status": "new",
    }
    updated_row = {
        **initial_row,
        "corroboration": json.dumps(
            {
                "reddit": {"recent_posts": 2},
                "instagram": {"status": "ready", "generated_hashtags": ["fourthwing"]},
            }
        ),
    }
    calls = {"count": 0}

    def fake_safe_query(sql, params=None):
        if "WHERE id = %s" not in sql:
            raise AssertionError(f"Unexpected query: {sql}")
        calls["count"] += 1
        return [initial_row] if calls["count"] == 1 else [updated_row]

    monkeypatch.setattr(alerts_route, "_safe_query", fake_safe_query)
    monkeypatch.setattr(
        alerts_route,
        "_refresh_kindle_alert_instagram",
        lambda *_args, **_kwargs: {
            "status": "ready",
            "generated_hashtags": ["fourthwing"],
        },
        raising=False,
    )
    monkeypatch.setattr(
        alerts_route,
        "_triage_alert_with_persisted_corroboration",
        lambda *_args, **_kwargs: None,
        raising=False,
    )
    monkeypatch.setattr(
        alerts_route,
        "_set_cached_corroboration",
        lambda *_args, **_kwargs: None,
        raising=False,
    )

    response = client.post("/api/alerts/42/refresh-instagram")

    assert response.status_code == 200
    body = response.json()
    assert body["corroboration"]["instagram"]["status"] == "ready"


def test_kindle_book_full_lazy_corroboration_excludes_instagram(monkeypatch):
    captured = {}

    monkeypatch.setattr(settings, "KEEPA_API_KEY", "test-keepa")
    monkeypatch.setattr(
        kindle_books_route,
        "_build_book_summary",
        lambda asin: {
            "book": {"asin": asin, "title": "Fourth Wing", "author": "Rebecca Yarros"},
            "categories": [],
            "raw_categories": [],
            "category_note": None,
            "tracking_category": None,
            "corroboration": None,
            "alert": {"id": 42, "status": "new", "topic_id": None},
            "latest_snapshot": "2026-03-14",
        },
    )
    monkeypatch.setattr(
        kindle_books_route,
        "_set_cached_corroboration",
        lambda asin, payload: captured.setdefault("cache", (asin, payload)),
    )
    monkeypatch.setattr(
        bsr_detector,
        "corroborate_spike",
        lambda asin, title, author, include_instagram=False: (
            captured.setdefault(
                "corroborate_call",
                {
                    "asin": asin,
                    "title": title,
                    "author": author,
                    "include_instagram": include_instagram,
                },
            )
            and {"reddit": {"recent_posts": 2}}
        ),
    )

    response = client.get("/api/kindle/book/B000TEST/full")

    assert response.status_code == 200
    assert response.json()["corroboration"]["reddit"]["recent_posts"] == 2
    assert captured["corroborate_call"]["include_instagram"] is False


def test_kindle_book_full_refresh_excludes_instagram(monkeypatch):
    captured = {}

    monkeypatch.setattr(settings, "KEEPA_API_KEY", "test-keepa")
    monkeypatch.setitem(
        sys.modules,
        "scripts.scan_kindle_categories",
        SimpleNamespace(
            _get_or_create_category=lambda *_args, **_kwargs: 133140,
            extract_current_price=lambda product: 4.99,
            store_bsr_history=lambda *_args, **_kwargs: None,
            upsert_book=lambda product, price: 7,
        ),
    )
    monkeypatch.setattr(
        kindle_books_route,
        "_keepa_json",
        lambda *_args, **_kwargs: {
            "products": [{"title": "Fourth Wing", "author": "Rebecca Yarros"}]
        },
    )
    monkeypatch.setattr(
        kindle_books_route, "_invalidate_kindle_categories_cache", lambda: None
    )
    monkeypatch.setattr(
        kindle_books_route, "_book_categories_with_timeline", lambda book_id: []
    )
    monkeypatch.setattr(
        kindle_books_route,
        "_normalize_book_categories",
        lambda raw: {"categories": [], "raw_categories": [], "category_note": None},
    )
    monkeypatch.setattr(
        kindle_books_route,
        "_tracking_category_from_normalized",
        lambda normalized: None,
    )
    monkeypatch.setattr(
        kindle_books_route,
        "_safe_query",
        lambda sql, params=None: (
            [
                {
                    "id": 7,
                    "asin": "B000TEST",
                    "title": "Fourth Wing",
                    "author": "Rebecca Yarros",
                    "price": 4.99,
                    "kindle_unlimited": False,
                    "star_rating": 4.7,
                    "review_count": 1200,
                    "note": None,
                    "note_updated_at": None,
                }
            ]
            if "FROM kindle_book" in sql
            else []
        ),
    )
    monkeypatch.setattr(
        kindle_books_route,
        "_set_cached_corroboration",
        lambda asin, payload: captured.setdefault("cache", (asin, payload)),
    )
    monkeypatch.setattr(
        bsr_detector,
        "corroborate_spike",
        lambda asin, title, author, include_instagram=False: (
            captured.setdefault(
                "corroborate_call",
                {
                    "asin": asin,
                    "title": title,
                    "author": author,
                    "include_instagram": include_instagram,
                },
            )
            and {"reddit": {"recent_posts": 3}}
        ),
    )

    response = client.get("/api/kindle/book/B000TEST/full?refresh=true")

    assert response.status_code == 200
    assert response.json()["corroboration"]["reddit"]["recent_posts"] == 3
    assert captured["corroborate_call"]["include_instagram"] is False
