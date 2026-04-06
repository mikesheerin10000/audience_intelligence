from api.services import kindle_books


def test_apply_kindle_alert_categories_uses_db_only_fallback_for_generic_rows(
    monkeypatch,
):
    def fail_expensive_tracking_categories(
        _book_ids: list[int],
    ) -> dict[int, str | None]:
        raise AssertionError("expected db-only tracked category fallback")

    monkeypatch.setattr(
        kindle_books.kindle_categories_service,
        "_tracking_categories_for_book_ids",
        fail_expensive_tracking_categories,
    )
    monkeypatch.setattr(
        kindle_books,
        "_stored_display_categories_for_book_ids",
        lambda book_ids: {},
    )
    monkeypatch.setattr(
        kindle_books.kindle_categories_service,
        "_tracked_category_names_for_book_ids",
        lambda book_ids: {277: "Thrillers"},
    )

    rows = [
        {
            "id": 2,
            "source": "kindle",
            "subject_title": "Needs Fallback",
            "book_id": 277,
            "details": {"category_name": "Kindle Store"},
            "source_ref": {"asin": "B002"},
        },
    ]

    result = kindle_books.apply_kindle_alert_categories(rows)

    assert result[0]["category"] == "Thrillers"


def test_apply_kindle_alert_categories_prefers_stored_display_category(
    monkeypatch,
):
    def fail_tracking_fallback(_book_ids: list[int]) -> dict[int, str | None]:
        raise AssertionError(
            "tracked fallback should not run when stored display exists"
        )

    monkeypatch.setattr(
        kindle_books,
        "_stored_display_categories_for_book_ids",
        lambda book_ids: {277: "Romantic Comedy"},
    )
    monkeypatch.setattr(
        kindle_books.kindle_categories_service,
        "_tracked_category_names_for_book_ids",
        fail_tracking_fallback,
    )

    rows = [
        {
            "id": 2,
            "source": "kindle",
            "subject_title": "Needs Fallback",
            "book_id": 277,
            "details": {"category_name": "Kindle Store"},
            "source_ref": {"asin": "B002"},
        },
    ]

    result = kindle_books.apply_kindle_alert_categories(rows)

    assert result[0]["category"] == "Romantic Comedy"


def test_apply_kindle_alert_categories_only_loads_tracking_categories_for_missing_rows(
    monkeypatch,
):
    requested_book_ids: list[int] = []

    def fake_tracking_categories(book_ids: list[int]) -> dict[int, str | None]:
        requested_book_ids.extend(book_ids)
        return {277: "Thrillers"}

    monkeypatch.setattr(
        kindle_books,
        "_stored_display_categories_for_book_ids",
        lambda book_ids: {},
    )
    monkeypatch.setattr(
        kindle_books.kindle_categories_service,
        "_tracked_category_names_for_book_ids",
        fake_tracking_categories,
    )

    rows = [
        {
            "id": 1,
            "source": "kindle",
            "subject_title": "Known Category",
            "book_id": 100,
            "details": {"category_name": "Fantasy"},
            "source_ref": {"asin": "B001"},
        },
        {
            "id": 2,
            "source": "kindle",
            "subject_title": "Needs Fallback",
            "book_id": 277,
            "details": {"category_name": "Kindle Store"},
            "source_ref": {"asin": "B002"},
        },
    ]

    result = kindle_books.apply_kindle_alert_categories(rows)

    assert requested_book_ids == [277]
    assert result[0]["category"] == "Fantasy"
    assert result[1]["category"] == "Thrillers"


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
