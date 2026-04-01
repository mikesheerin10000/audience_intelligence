from datetime import date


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


def test_store_unified_alert_skips_kindle_duplicates_within_cooldown(monkeypatch):
    import engine.base_detector as base_detector

    writes = []

    def fake_execute_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if (
            "FROM discovery_alert" in normalized
            and "source_ref->>'asin' = %s" in normalized
        ):
            return [{"id": 41}]
        return []

    def fake_execute_write(sql, params=None):
        writes.append((_normalize_sql(sql), params))
        return [{"id": 99}]

    monkeypatch.setattr(
        base_detector, "execute_query", fake_execute_query, raising=False
    )
    monkeypatch.setattr(base_detector, "execute_write", fake_execute_write)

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
