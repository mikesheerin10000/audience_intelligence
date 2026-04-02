from api.routes import alerts
from api.services import kindle_categories


def _normalize_sql(sql: str) -> str:
    return " ".join(sql.split())


def test_list_alerts_uses_stable_order_for_supported_sorts(monkeypatch):
    captured_sql: list[str] = []

    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        captured_sql.append(normalized)
        if "COUNT(*)" in normalized:
            return [{"total": 0}]
        return []

    monkeypatch.setattr(alerts, "_safe_query", fake_query)

    expectations = {
        "biggest": "ORDER BY improvement DESC, detected_date DESC, id DESC",
        "oldest": "ORDER BY detected_date ASC, id ASC",
        "best_bsr": "ORDER BY current_value ASC NULLS LAST, detected_date DESC, id DESC",
        "title": "ORDER BY subject_title ASC, detected_date DESC, id DESC",
    }

    for sort, expected_order in expectations.items():
        captured_sql.clear()

        response = alerts.list_alerts(sort=sort)

        assert response == {"items": [], "total": 0}
        assert len(captured_sql) == 2
        assert expected_order in captured_sql[1]


def test_list_alerts_falls_back_to_detected_date_desc_for_unknown_sort(monkeypatch):
    captured_sql: list[str] = []

    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        captured_sql.append(normalized)
        if "COUNT(*)" in normalized:
            return [{"total": 0}]
        return []

    monkeypatch.setattr(alerts, "_safe_query", fake_query)

    response = alerts.list_alerts(sort="not-a-real-sort")

    assert response == {"items": [], "total": 0}
    assert len(captured_sql) == 2
    assert "ORDER BY detected_date DESC, id DESC" in captured_sql[1]


def test_list_alerts_supports_tiktok_source_alias(monkeypatch):
    captured_sql: list[str] = []

    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        captured_sql.append(normalized)
        if "COUNT(*)" in normalized:
            return [{"total": 0}]
        return []

    monkeypatch.setattr(alerts, "_safe_query", fake_query)

    response = alerts.list_alerts(source="tiktok", triage_status="high")

    assert response == {"items": [], "total": 0}
    assert len(captured_sql) == 2
    assert "source IN ('tiktok_group', 'tiktok_book')" in captured_sql[1]
    assert "triage_status = %s" in captured_sql[1]


def test_list_alerts_uses_python_path_for_kindle_category_name_filter(monkeypatch):
    captured_sql: list[str] = []
    captured_params: list[list[object] | None] = []

    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        captured_sql.append(normalized)
        captured_params.append(params)
        return []

    monkeypatch.setattr(alerts, "_safe_query", fake_query)

    response = alerts.list_alerts(
        source="kindle",
        status="new",
        category_name="LGBTQ+",
        subject_type=None,
        max_age_days=None,
        spike_type=None,
        category_id=None,
        min_improvement=None,
        max_bsr=None,
        tracked_only=False,
        kindle_unlimited=None,
        triage_status=None,
    )

    assert response == {"items": [], "total": 0}
    assert len(captured_sql) == 1
    assert "NULLIF(details->>'category_name', '')" not in captured_sql[0]
    assert "SELECT 1 FROM kindle_category kc" not in captured_sql[0]
    assert captured_params[0][0] == "new"
    assert "kindle" in captured_params[0]
    assert "LGBTQ+" not in captured_params[0]


def test_list_alerts_sorts_kindle_results_by_normalized_category(monkeypatch):
    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if "COUNT(*)" in normalized:
            return [{"total": 2}]
        return [
            {
                "id": 2,
                "source": "kindle",
                "subject_title": "Zeta",
                "subject_author": None,
                "details": {"category_name": "Kindle Store"},
                "source_ref": {"book_id": 277, "asin": "B002"},
                "detected_date": "2026-03-30",
            },
            {
                "id": 1,
                "source": "kindle",
                "subject_title": "Alpha",
                "subject_author": None,
                "details": {"category_name": "Fantasy"},
                "source_ref": {"book_id": 100, "asin": "B001"},
                "detected_date": "2026-03-30",
            },
        ]

    monkeypatch.setattr(alerts, "_safe_query", fake_query)
    monkeypatch.setattr(
        kindle_categories,
        "_tracking_categories_for_book_ids",
        lambda book_ids: {277: "Thrillers", 100: "Fantasy"},
    )

    response = alerts.list_alerts(source="kindle", sort="category")

    assert response["total"] == 2
    assert [item["subject_title"] for item in response["items"]] == ["Alpha", "Zeta"]
    assert [item["category"] for item in response["items"]] == ["Fantasy", "Thrillers"]


def test_list_alerts_filters_kindle_results_by_normalized_category(monkeypatch):
    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if "COUNT(*)" in normalized:
            return [{"total": 2}]
        return [
            {
                "id": 10,
                "source": "kindle",
                "subject_title": "The Tenant",
                "subject_author": "Freida McFadden",
                "details": {"category_name": "Kindle Store"},
                "source_ref": {"book_id": 277, "asin": "B0DQFK5WVD"},
                "detected_date": "2026-03-30",
            },
            {
                "id": 11,
                "source": "kindle",
                "subject_title": "Cozy Pick",
                "subject_author": "Jane Doe",
                "details": {"category_name": "Cozy Mystery"},
                "source_ref": {"book_id": 278, "asin": "B000COZY"},
                "detected_date": "2026-03-30",
            },
        ]

    monkeypatch.setattr(alerts, "_safe_query", fake_query)
    monkeypatch.setattr(
        kindle_categories,
        "_tracking_categories_for_book_ids",
        lambda book_ids: {277: "Thrillers", 278: "Cozy Mystery"},
    )

    response = alerts.list_alerts(source="kindle", category_name="Thrillers")

    assert response["total"] == 1
    assert [item["subject_title"] for item in response["items"]] == ["The Tenant"]
    assert response["items"][0]["category"] == "Thrillers"


def test_persist_refreshed_kindle_alert_preserves_prior_positive_corroboration(
    monkeypatch,
):
    captured: dict[str, object] = {}

    monkeypatch.setattr(
        alerts,
        "_build_alert_origin_payload",
        lambda row: {"source": row["source"]},
    )
    monkeypatch.setattr(
        alerts,
        "_triage_alert_with_persisted_corroboration",
        lambda alert_id, corroboration, spike_source, origin: captured.update(
            {
                "alert_id": alert_id,
                "corroboration": corroboration,
                "spike_source": spike_source,
                "origin": origin,
            }
        ),
    )
    monkeypatch.setattr(
        alerts,
        "_set_cached_corroboration",
        lambda asin, payload: captured.update({"asin": asin, "cached": payload}),
    )
    monkeypatch.setattr(
        alerts,
        "_safe_query",
        lambda sql, params=None: [
            {
                "id": 7,
                "source": "kindle",
                "source_ref": {"asin": "B123"},
                "corroboration": captured["corroboration"],
            }
        ],
    )

    prior = {
        "instagram": {
            "status": "ready",
            "summary": {"sample_post_count": 4},
            "top_posts": [{"id": "ig-1"}],
        }
    }
    refreshed = {
        "instagram": {
            "status": "rate_limited",
            "error": "provider_rate_limited",
        }
    }

    result = alerts._persist_refreshed_kindle_alert(
        7,
        {
            "id": 7,
            "source": "kindle",
            "corroboration": prior,
        },
        "B123",
        refreshed,
    )

    assert captured["corroboration"] == prior
    assert captured["cached"] == prior
    assert result["corroboration"] == prior
