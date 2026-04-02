from api.routes import alerts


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


def test_list_alerts_excludes_dismissed_alerts_for_active_tracked_topics(monkeypatch):
    captured_sql: list[str] = []

    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        captured_sql.append(normalized)
        if "COUNT(*)" in normalized:
            return [{"total": 0}]
        return []

    monkeypatch.setattr(alerts, "_safe_query", fake_query)

    response = alerts.list_alerts(status="dismissed")

    assert response == {"items": [], "total": 0}
    assert len(captured_sql) == 2
    assert (
        "NOT EXISTS (SELECT 1 FROM topic_watchlist tw WHERE tw.topic_id = discovery_alert.topic_id AND tw.is_active = TRUE)"
        in captured_sql[1]
    )


def test_list_alerts_supports_kindle_category_name_filter(monkeypatch):
    captured_sql: list[str] = []
    captured_params: list[list[object] | None] = []

    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        captured_sql.append(normalized)
        captured_params.append(params)
        if "COUNT(*)" in normalized:
            return [{"total": 0}]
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
    assert len(captured_sql) == 2
    assert "NULLIF(details->>'category_name', '')" in captured_sql[1]
    assert "details->>'tracking_category'" in captured_sql[1]
    assert "SELECT 1 FROM kindle_category kc" in captured_sql[1]
    assert "kc.tracked = TRUE" in captured_sql[1]
    assert captured_params[0][0] == "new"
    assert "kindle" in captured_params[0]
    assert captured_params[0].count("LGBTQ+") == 2
    assert captured_params[1].count("LGBTQ+") == 2


def test_list_alerts_attaches_display_ai_digest(monkeypatch):
    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if "COUNT(*)" in normalized:
            return [{"total": 1}]
        return [
            {
                "id": 77,
                "source": "kindle",
                "alert_type": "spike",
                "subject_type": "book",
                "subject_title": "Fourth Wing",
                "subject_author": "Rebecca Yarros",
                "source_ref": {},
                "spike_metric": "bsr",
                "current_value": 120,
                "avg_7d": 200,
                "avg_30d": 240,
                "improvement": 0.8,
                "details": {},
                "corroboration": {
                    "ai_digest": {
                        "summary": "AI Brief: Cross-platform demand is durable."
                    },
                    "serpapi_news": {"matched_results": 3, "unique_sources": 2},
                },
                "topic_id": None,
                "detected_date": "2026-03-31",
                "status": "new",
                "corroboration_score": 12.3,
                "triage_status": "high",
                "triage_reasons": [],
                "triage_source_scores": {},
            }
        ]

    monkeypatch.setattr(alerts, "_safe_query", fake_query)

    response = alerts.list_alerts()

    assert response["total"] == 1
    assert (
        response["items"][0]["ai_digest"]
        == "AI Brief: Cross-platform demand is durable."
    )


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
