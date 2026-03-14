from fastapi.testclient import TestClient

from api.app import app
from api.routes import kindle as kindle_route
from engine import bsr_detector

client = TestClient(app)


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
        lambda title, author: ["fourthwing", "bookstagram", "rebeccayarros"],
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
        lambda asin, title, author, force=False: {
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

    response = client.post("/api/kindle/book/B000TEST/instagram/refresh")

    assert response.status_code == 200
    body = response.json()
    assert body["instagram"]["status"] == "ready"
    assert body["corroboration"]["instagram"]["generated_hashtags"] == ["fourthwing"]
    assert body["corroboration"]["reddit"] == {"recent_posts": 2}
    assert captured["cache"][0] == "B000TEST"
    assert captured["persist"][0] == "B000TEST"
