from datetime import datetime, timezone

import engine.corroboration as corr_mod


class FakeRateLimitError(Exception):
    def __init__(self):
        super().__init__((495, "Maximum requests limit reached for today.", 0))
        self.status_code = 495


def test_corroborate_tiktok_returns_rate_limited_payload(monkeypatch):
    import sources.tiktok as tiktok_mod

    monkeypatch.setattr(corr_mod, "ENSEMBLEDATA_API_TOKEN", "token")
    monkeypatch.setattr(
        corr_mod, "build_book_query_candidates", lambda title, author: [title]
    )
    monkeypatch.setattr(
        tiktok_mod,
        "fetch_keyword_posts",
        lambda keyword, period="7": (_ for _ in ()).throw(FakeRateLimitError()),
    )

    result = corr_mod._corroborate_tiktok("The Way Love Feels", "Katherina Maura")

    assert result == {
        "status": "rate_limited",
        "error": "provider_rate_limited",
        "source_api": "ensembledata_tiktok_keyword_search",
    }


def test_corroborate_instagram_returns_rate_limited_payload(monkeypatch):
    monkeypatch.setattr(corr_mod, "ENSEMBLEDATA_API_TOKEN", "token")
    monkeypatch.setattr(corr_mod, "OPENROUTER_API_KEY", "")
    monkeypatch.setattr(
        corr_mod,
        "_instagram_utcnow",
        lambda: datetime(2026, 3, 30, tzinfo=timezone.utc),
    )
    monkeypatch.setattr(
        corr_mod,
        "_fetch_instagram_keyword_signal",
        lambda title, author=None: (_ for _ in ()).throw(FakeRateLimitError()),
    )

    result = corr_mod._corroborate_instagram("The Way Love Feels", "Katherina Maura")

    assert result == {
        "status": "rate_limited",
        "generated_hashtags": [],
        "matched_hashtags": [],
        "summary": {
            "sample_post_count": 0,
            "total_likes": 0,
            "total_comments": 0,
            "unique_creators": 0,
        },
        "top_posts": [],
        "refreshed_at": "2026-03-30T00:00:00+00:00",
        "source_api": "ensembledata_instagram_search",
        "error": "provider_rate_limited",
    }
