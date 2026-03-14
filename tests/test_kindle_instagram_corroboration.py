from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from api.app import app
from api.routes import kindle as kindle_route
from engine import bsr_detector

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
        kindle_route,
        "_get_keepa_category_context",
        lambda amazon_node_id: context.get(str(amazon_node_id)),
    )

    normalized = kindle_route._normalize_book_categories(raw_categories)

    assert sorted(c["category_name"] for c in normalized["categories"]) == [
        "Contemporary Christian Romance",
        "Contemporary Romance",
    ]
    raw_by_id = {c["category_id"]: c for c in normalized["raw_categories"]}
    assert raw_by_id[102]["resolved_name"] == "Contemporary Christian Romance"
    assert raw_by_id[102]["visible_in_default"] is True
    assert raw_by_id[103]["category_name"] == "cat_8917424011"
    assert raw_by_id[103]["visible_in_default"] is False
    assert "could not be resolved" in raw_by_id[103]["note"]
    assert normalized["category_note"] == (
        "Amazon/Keepa sometimes returns overlapping or raw category nodes. "
        "We clean those up here so you see the clearest category view."
    )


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

    monkeypatch.setattr(kindle_route, "_safe_query", fake_query)
    monkeypatch.setattr(
        kindle_route, "_book_categories_with_timeline", lambda book_id: raw_categories
    )
    monkeypatch.setattr(kindle_route, "_get_cached_corroboration", lambda asin: None)
    monkeypatch.setattr(
        kindle_route,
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
                    "note": "Shown as Contemporary Romance in the cleaned view.",
                }
            ],
            "category_note": (
                "Amazon/Keepa sometimes returns overlapping or raw category nodes. "
                "We clean those up here so you see the clearest category view."
            ),
        },
    )

    summary = kindle_route._build_book_summary("B000TEST")

    assert summary is not None
    assert summary["categories"][0]["category_name"] == "Contemporary Romance"
    assert summary["raw_categories"][0]["category_name"] == "Contemporary"
    assert summary["category_note"] == (
        "Amazon/Keepa sometimes returns overlapping or raw category nodes. "
        "We clean those up here so you see the clearest category view."
    )
    assert summary["latest_snapshot"] == "2026-03-14"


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
    monkeypatch.setattr(bsr_detector, "OPENROUTER_API_KEY", "test-openrouter")
    monkeypatch.setattr(bsr_detector, "ENSEMBLEDATA_API_TOKEN", "test-ensemble")
    monkeypatch.setattr(
        bsr_detector,
        "_generate_instagram_hashtags",
        lambda title, author: ["fourthwing", "rebeccayarros"],
    )
    monkeypatch.setattr(
        bsr_detector,
        "_fetch_instagram_hashtag_signal",
        lambda hashtag: {
            "hashtag": hashtag,
            "media_count": 100,
            "sample_posts": [
                {
                    "id": f"{hashtag}-1",
                    "author": hashtag,
                    "caption": f"{hashtag} caption",
                    "likes": 5,
                    "comments": 1,
                }
            ],
        },
    )

    payload = bsr_detector._corroborate_instagram("Fourth Wing", "Rebecca Yarros")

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
    monkeypatch.setattr(bsr_detector, "OPENROUTER_API_KEY", "test-openrouter")
    monkeypatch.setattr(bsr_detector, "ENSEMBLEDATA_API_TOKEN", "test-ensemble")

    def boom(title, author):
        raise RuntimeError("boom")

    monkeypatch.setattr(bsr_detector, "_generate_instagram_hashtags", boom)

    payload = bsr_detector._corroborate_instagram("Fourth Wing", "Rebecca Yarros")

    assert payload["status"] == "error"
    assert payload["error"] == "instagram_corroboration_failed"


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

    monkeypatch.setattr(bsr_detector, "_instagram_utcnow", lambda: now)

    def should_not_run(title, author):
        raise AssertionError("cooldown should reuse the existing payload")

    monkeypatch.setattr(bsr_detector, "_corroborate_instagram", should_not_run)

    payload = bsr_detector.corroborate_instagram_for_book(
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

    monkeypatch.setattr(bsr_detector, "_instagram_utcnow", lambda: now)
    monkeypatch.setattr(
        bsr_detector,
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

    payload = bsr_detector.corroborate_instagram_for_book(
        "B000TEST",
        "Fourth Wing",
        "Rebecca Yarros",
        force=True,
        existing_instagram=recent_payload,
    )

    assert payload["generated_hashtags"] == ["fresh"]


def test_corroborate_spike_includes_instagram_payload(monkeypatch):
    monkeypatch.setattr(
        bsr_detector, "corroborate_google_trends", lambda title, author: None
    )
    monkeypatch.setattr(bsr_detector, "corroborate_wikipedia", lambda title: None)
    monkeypatch.setattr(bsr_detector, "corroborate_reddit", lambda title: None)
    monkeypatch.setattr(bsr_detector, "_corroborate_tiktok", lambda title: None)
    monkeypatch.setattr(
        bsr_detector,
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

    payload = bsr_detector.corroborate_spike(
        "B000TEST", "Fourth Wing", "Rebecca Yarros"
    )

    assert payload["instagram"]["status"] == "ready"
    assert payload["instagram"]["generated_hashtags"] == ["fourthwing"]


def test_refresh_instagram_endpoint_updates_corroboration(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        kindle_route,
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
        kindle_route,
        "_set_cached_corroboration",
        lambda asin, payload: captured.setdefault("cache", (asin, payload)),
    )
    monkeypatch.setattr(
        kindle_route,
        "_persist_instagram_corroboration",
        lambda asin, instagram_payload: captured.setdefault(
            "persist", (asin, instagram_payload)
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
        kindle_route,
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
        kindle_route, "_set_cached_corroboration", lambda asin, payload: None
    )
    monkeypatch.setattr(
        kindle_route,
        "_persist_instagram_corroboration",
        lambda asin, instagram_payload: None,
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
        kindle_route,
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
        kindle_route, "_set_cached_corroboration", lambda asin, payload: None
    )
    monkeypatch.setattr(
        kindle_route,
        "_persist_instagram_corroboration",
        lambda asin, instagram_payload: None,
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
