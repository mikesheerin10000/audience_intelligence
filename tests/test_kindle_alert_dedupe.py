from datetime import date

import pytest


def _normalize_sql(sql: str) -> str:
    return " ".join(sql.split())


def test_store_alert_upserts_same_day_kindle_rows(monkeypatch):
    import engine.base_detector as base_detector
    import engine.bsr_detector as bsr_detector

    captured = {"sql": None}

    def fake_execute_write(sql, params=None):
        captured["sql"] = _normalize_sql(sql)
        return []

    monkeypatch.setattr(bsr_detector, "execute_write", fake_execute_write)
    monkeypatch.setattr(base_detector, "store_unified_alert", lambda alert: 123)

    bsr_detector.store_alert(
        {
            "book_id": 10,
            "category_id": 22,
            "asin": "B000TEST",
            "alert_type": "bsr_spike",
            "spike_type": "promo",
            "bsr_current": 50,
            "bsr_7d_avg": 90.0,
            "bsr_30d_avg": 500.0,
            "bsr_improvement": 0.9,
            "price_current": 0.99,
            "price_30d_avg": 2.99,
            "is_likely_promo": True,
            "detected_date": date(2026, 3, 11),
            "title": "Duplicate Kindle Book",
            "author": "A. Author",
        },
        {},
    )

    assert (
        "ON CONFLICT (book_id, category_id, asin, detected_date) DO UPDATE SET"
        in captured["sql"]
    )


def test_find_existing_kindle_alert_only_looks_backward_within_cooldown(
    monkeypatch,
):
    import engine.base_detector as base_detector

    captured = {"sql": None, "params": None}

    def fake_execute_query(sql, params=None):
        captured["sql"] = _normalize_sql(sql)
        captured["params"] = params
        return []

    monkeypatch.setattr(
        base_detector, "execute_query", fake_execute_query, raising=False
    )

    result = base_detector._find_existing_kindle_alert(
        base_detector.DetectedAlert(
            source="kindle",
            alert_type="bsr_spike",
            subject_type="book",
            subject_title="Duplicate Kindle Book",
            subject_author="A. Author",
            source_ref={"asin": "B000TEST", "book_id": 10, "category_id": 22},
            spike_metric="bsr",
            detected_date=date(2026, 3, 11),
        )
    )

    assert result is None
    assert "detected_date BETWEEN %s AND %s" not in captured["sql"]
    assert "detected_date >= %s" in captured["sql"]
    assert "detected_date <= %s" in captured["sql"]
    assert captured["params"] == (
        "B000TEST",
        "bsr",
        date(2026, 3, 4),
        date(2026, 3, 11),
    )


def test_find_existing_tiktok_book_alert_only_looks_backward_within_cooldown(
    monkeypatch,
):
    import engine.base_detector as base_detector

    captured = {"sql": None, "params": None}

    def fake_execute_query(sql, params=None):
        captured["sql"] = _normalize_sql(sql)
        captured["params"] = params
        return []

    monkeypatch.setattr(
        base_detector, "execute_query", fake_execute_query, raising=False
    )

    result = base_detector._find_existing_tiktok_book_alert(
        base_detector.DetectedAlert(
            source="tiktok_book",
            alert_type="book_mention_spike",
            subject_type="book",
            subject_title="Duplicate TikTok Book",
            subject_author="A. Author",
            source_ref={"book_title": "Duplicate TikTok Book", "group_ids": [4, 14]},
            spike_metric="total_views",
            detected_date=date(2026, 4, 28),
        )
    )

    assert result is None
    assert "source = 'tiktok_book'" in captured["sql"]
    assert "detected_date BETWEEN %s AND %s" not in captured["sql"]
    assert "detected_date >= %s" in captured["sql"]
    assert "detected_date <= %s" in captured["sql"]
    assert captured["params"] == (
        "duplicate tiktok book",
        "a. author",
        "total_views",
        date(2026, 4, 21),
        date(2026, 4, 28),
    )


def test_alert_cooldown_days_rejects_unknown_sources():
    import engine.base_detector as base_detector

    alert = base_detector.DetectedAlert(
        source="instagram_group",
        alert_type="mention_spike",
        subject_type="keyword",
        subject_title="Unknown Source",
        detected_date=date(2026, 4, 28),
    )

    with pytest.raises(ValueError, match="Unsupported alert cooldown source"):
        base_detector._alert_cooldown_days(alert)


@pytest.mark.parametrize(
    ("source", "label"),
    [
        ("kindle", "Kindle"),
        ("tiktok_book", "TikTok book"),
    ],
)
def test_alert_source_label_preserves_human_log_names(source, label):
    import engine.base_detector as base_detector

    alert = base_detector.DetectedAlert(
        source=source,
        alert_type="mention_spike",
        subject_type="book",
        subject_title="Log Source",
        detected_date=date(2026, 4, 28),
    )

    assert base_detector._alert_source_label(alert) == label


@pytest.mark.parametrize("status", ["new", "promoted"])
def test_store_unified_alert_refreshes_active_kindle_duplicates_within_cooldown(
    monkeypatch, status
):
    import engine.base_detector as base_detector
    import engine.triage as triage_module

    writes = []
    triage_calls = []

    def fake_execute_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if (
            "FROM discovery_alert" in normalized
            and "source_ref->>'asin' = %s" in normalized
        ):
            return [{"id": 41, "status": status}]
        return []

    def fake_execute_write(sql, params=None):
        writes.append((_normalize_sql(sql), params))
        return [{"id": 99}]

    def fake_triage_alert(*args, **kwargs):
        triage_calls.append((args, kwargs))
        return None

    monkeypatch.setattr(
        base_detector, "execute_query", fake_execute_query, raising=False
    )
    monkeypatch.setattr(base_detector, "execute_write", fake_execute_write)
    monkeypatch.setattr(triage_module, "triage_alert", fake_triage_alert)

    alert = base_detector.DetectedAlert(
        source="kindle",
        alert_type="bsr_spike",
        subject_type="book",
        subject_title="Duplicate Kindle Book",
        subject_author="A. Author",
        source_ref={"asin": "B000TEST", "book_id": 10, "category_id": 22},
        spike_metric="bsr",
        current_value=50,
        avg_7d=90.0,
        avg_30d=500.0,
        improvement=0.9,
        details={"is_likely_promo": True},
        corroboration={"google_trends": {"score": 10}},
        detected_date=date(2026, 3, 11),
    )

    result = base_detector.store_unified_alert(alert)

    assert result == 41
    assert len(writes) == 1
    assert writes[0][0].startswith("UPDATE discovery_alert SET")
    assert triage_calls == [
        (
            (
                41,
                {"google_trends": {"score": 10}},
                "kindle",
            ),
            {
                "origin": {
                    "spike_metric": "bsr",
                    "current_value": 50,
                    "avg_7d": 90.0,
                    "avg_30d": 500.0,
                    "improvement": 0.9,
                    "details": {"is_likely_promo": True},
                },
                "persist_corroboration": {"google_trends": {"score": 10}},
            },
        )
    ]


@pytest.mark.parametrize("status", ["dismissed", "archived"])
def test_store_unified_alert_respects_suppressed_kindle_duplicates_within_cooldown(
    monkeypatch, status
):
    import engine.base_detector as base_detector
    import engine.triage as triage_module

    writes = []
    triage_calls = []

    def fake_execute_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if (
            "FROM discovery_alert" in normalized
            and "source_ref->>'asin' = %s" in normalized
        ):
            return [{"id": 41, "status": status}]
        return []

    def fake_execute_write(sql, params=None):
        writes.append((_normalize_sql(sql), params))
        return [{"id": 99}]

    def fake_triage_alert(*args, **kwargs):
        triage_calls.append((args, kwargs))
        return None

    monkeypatch.setattr(
        base_detector, "execute_query", fake_execute_query, raising=False
    )
    monkeypatch.setattr(base_detector, "execute_write", fake_execute_write)
    monkeypatch.setattr(triage_module, "triage_alert", fake_triage_alert)

    alert = base_detector.DetectedAlert(
        source="kindle",
        alert_type="bsr_spike",
        subject_type="book",
        subject_title="Duplicate Kindle Book",
        subject_author="A. Author",
        source_ref={"asin": "B000TEST", "book_id": 10, "category_id": 22},
        spike_metric="bsr",
        current_value=50,
        avg_7d=90.0,
        avg_30d=500.0,
        improvement=0.9,
        details={"is_likely_promo": True},
        detected_date=date(2026, 3, 11),
    )

    result = base_detector.store_unified_alert(alert)

    assert result == 41
    assert writes == []
    assert triage_calls == []


@pytest.mark.parametrize("status", ["new", "promoted"])
def test_store_unified_alert_refreshes_active_tiktok_book_duplicates_within_cooldown(
    monkeypatch, status
):
    import engine.base_detector as base_detector
    import engine.triage as triage_module

    writes = []
    triage_calls = []

    def fake_execute_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if (
            "FROM discovery_alert" in normalized
            and "source = 'tiktok_book'" in normalized
        ):
            return [{"id": 55, "status": status}]
        return []

    def fake_execute_write(sql, params=None):
        writes.append((_normalize_sql(sql), params))
        return [{"id": 99}]

    def fake_triage_alert(*args, **kwargs):
        triage_calls.append((args, kwargs))
        return None

    monkeypatch.setattr(
        base_detector, "execute_query", fake_execute_query, raising=False
    )
    monkeypatch.setattr(base_detector, "execute_write", fake_execute_write)
    monkeypatch.setattr(triage_module, "triage_alert", fake_triage_alert)

    alert = base_detector.DetectedAlert(
        source="tiktok_book",
        alert_type="book_mention_spike",
        subject_type="book",
        subject_title="Duplicate TikTok Book",
        subject_author="A. Author",
        source_ref={"book_title": "Duplicate TikTok Book", "group_ids": [4, 14]},
        spike_metric="total_views",
        current_value=37939,
        avg_7d=37939,
        avg_30d=19190,
        improvement=0.977,
        details={"velocity_ratio": 1.98},
        corroboration={"reddit": {"score": 10}},
        detected_date=date(2026, 4, 28),
    )

    result = base_detector.store_unified_alert(alert)

    assert result == 55
    assert len(writes) == 1
    assert writes[0][0].startswith("UPDATE discovery_alert SET")
    assert triage_calls == [
        (
            (
                55,
                {"reddit": {"score": 10}},
                "tiktok_book",
            ),
            {
                "origin": {
                    "spike_metric": "total_views",
                    "current_value": 37939,
                    "avg_7d": 37939,
                    "avg_30d": 19190,
                    "improvement": 0.977,
                    "details": {"velocity_ratio": 1.98},
                },
                "persist_corroboration": {"reddit": {"score": 10}},
            },
        )
    ]


@pytest.mark.parametrize("status", ["dismissed", "archived"])
def test_store_unified_alert_respects_suppressed_tiktok_book_duplicates_within_cooldown(
    monkeypatch, status
):
    import engine.base_detector as base_detector
    import engine.triage as triage_module

    writes = []
    triage_calls = []

    def fake_execute_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if (
            "FROM discovery_alert" in normalized
            and "source = 'tiktok_book'" in normalized
        ):
            return [{"id": 55, "status": status}]
        return []

    def fake_execute_write(sql, params=None):
        writes.append((_normalize_sql(sql), params))
        return [{"id": 99}]

    def fake_triage_alert(*args, **kwargs):
        triage_calls.append((args, kwargs))
        return None

    monkeypatch.setattr(
        base_detector, "execute_query", fake_execute_query, raising=False
    )
    monkeypatch.setattr(base_detector, "execute_write", fake_execute_write)
    monkeypatch.setattr(triage_module, "triage_alert", fake_triage_alert)

    alert = base_detector.DetectedAlert(
        source="tiktok_book",
        alert_type="book_mention_spike",
        subject_type="book",
        subject_title="Duplicate TikTok Book",
        subject_author="A. Author",
        source_ref={"book_title": "Duplicate TikTok Book", "group_ids": [4, 14]},
        spike_metric="total_views",
        detected_date=date(2026, 4, 28),
    )

    result = base_detector.store_unified_alert(alert)

    assert result == 55
    assert writes == []
    assert triage_calls == []
