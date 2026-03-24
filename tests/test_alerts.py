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
