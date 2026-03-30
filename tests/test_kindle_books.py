from api.services import kindle_books


def test_persist_instagram_corroboration_preserves_prior_positive_payload(
    monkeypatch,
):
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        kindle_books,
        "_safe_write",
        lambda sql, params=None: captured.update({"sql": sql, "params": params}) or [],
    )

    kindle_books._persist_instagram_corroboration(
        "B123",
        {
            "status": "rate_limited",
            "error": "provider_rate_limited",
        },
        current_corroboration={
            "instagram": {
                "status": "ready",
                "summary": {"sample_post_count": 5},
                "top_posts": [{"id": "ig-1"}],
            }
        },
    )

    assert "SET corroboration = %s::jsonb" in captured["sql"]
    assert captured["params"] == [
        "B123",
        '{"instagram": {"status": "ready", "summary": {"sample_post_count": 5}, "top_posts": [{"id": "ig-1"}]}}',
    ]
