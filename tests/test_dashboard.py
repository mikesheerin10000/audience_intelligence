from datetime import date

from api.routes import dashboard


def _normalize_sql(sql: str) -> str:
    return " ".join(sql.split())


def _fake_dashboard_query(sql, params=None):
    normalized = _normalize_sql(sql)
    if "FROM topic_watchlist tw" in normalized:
        return [
            {
                "id": 1,
                "display_name": "Tracked Book",
                "category": "Books",
                "subcategory": None,
                "status": "active",
                "last_seen_at": None,
            }
        ]
    if "FROM topic_score" in normalized and "WITH latest AS" in normalized:
        return []
    if "COUNT(DISTINCT source)" in normalized:
        return []
    if "FROM discovery_alert da" in normalized:
        kindle_rows = [
            {
                "id": 11,
                "source": "kindle",
                "subject_title": "Kindle Book",
                "subject_author": "A. Author",
                "spike_metric": "bsr",
                "improvement": 0.8,
                "detected_date": date(2026, 3, 16),
                "topic_id": None,
                "alert_type": "spike",
                "asin": "B000TEST",
                "group_ids": None,
                "book_title": None,
            }
        ]
        if "da.source IN ('kindle', 'tiktok_book')" in normalized:
            return [
                *kindle_rows,
                {
                    "id": 12,
                    "source": "tiktok_book",
                    "subject_title": "Skybound",
                    "subject_author": None,
                    "spike_metric": "posts",
                    "improvement": 2.1,
                    "detected_date": date(2026, 3, 15),
                    "topic_id": None,
                    "alert_type": "spike",
                    "asin": None,
                    "group_ids": [11, 12],
                    "book_title": "Skybound",
                },
            ]
        if "da.source = 'kindle'" in normalized:
            return kindle_rows
        return [
            *kindle_rows,
            {
                "id": 12,
                "source": "tiktok_book",
                "subject_title": "Skybound",
                "subject_author": None,
                "spike_metric": "posts",
                "improvement": 2.1,
                "detected_date": date(2026, 3, 15),
                "topic_id": None,
                "alert_type": "spike",
                "asin": None,
                "group_ids": [11, 12],
                "book_title": "Skybound",
            },
            {
                "id": 13,
                "source": "tiktok_group",
                "subject_title": "Romantasy Group",
                "subject_author": None,
                "spike_metric": "posts",
                "improvement": 2.4,
                "detected_date": date(2026, 3, 14),
                "topic_id": None,
                "alert_type": "spike",
                "asin": None,
                "group_ids": [11],
                "book_title": None,
            },
        ]
    if "corroboration->'ai_digest'->>'summary' AS ai_digest" in normalized:
        return []
    if "SELECT triage_status, COUNT(*) AS cnt" in normalized:
        return []
    if "metric_name IN" in normalized:
        return []
    if "triage_status = 'high'" in normalized and "COUNT(*)" in normalized:
        return [{"cnt": 0}]
    if "triage_status = 'high'" in normalized:
        return []
    raise AssertionError(sql)


def test_build_summary_returns_kindle_and_tiktok_book_discoveries(monkeypatch):
    monkeypatch.setattr(dashboard, "_safe_query", _fake_dashboard_query)

    summary = dashboard._build_summary()

    assert summary["new_discoveries"] == [
        {
            "topic_id": None,
            "display_name": "Kindle Book",
            "headline": "Kindle Book (+80%)",
            "source": "kindle",
            "signal_level": "Early but rising",
            "asin": "B000TEST",
            "group_ids": None,
            "book_title": None,
        },
        {
            "topic_id": None,
            "display_name": "Skybound",
            "headline": "Skybound (+210%)",
            "source": "tiktok_book",
            "signal_level": "Breakout signal",
            "asin": None,
            "group_ids": [11, 12],
            "book_title": "Skybound",
        },
    ]


def test_build_summary_counts_only_filtered_discoveries(monkeypatch):
    monkeypatch.setattr(dashboard, "_safe_query", _fake_dashboard_query)

    summary = dashboard._build_summary()

    assert summary["new_alert_count"] == 2
    assert summary["summary_line"].endswith("2 new alerts in the last 30 days")


def test_build_summary_uses_30_day_dashboard_window(monkeypatch):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 3, 31)

    captured = {"discovery_cutoff": None, "finding_cutoff": None, "count_cutoff": None}

    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if "FROM topic_watchlist tw" in normalized:
            return [
                {
                    "id": 1,
                    "display_name": "Tracked Book",
                    "category": "Books",
                    "subcategory": None,
                    "status": "active",
                    "last_seen_at": None,
                }
            ]
        if "FROM topic_score" in normalized and "WITH latest AS" in normalized:
            return []
        if "COUNT(DISTINCT source)" in normalized:
            return []
        if "da.source IN ('kindle', 'tiktok_book')" in normalized:
            captured["discovery_cutoff"] = params[0]
            return []
        if "corroboration->'ai_digest'->>'summary' AS ai_digest" in normalized:
            captured["finding_cutoff"] = params[1]
            return []
        if "SELECT triage_status, COUNT(*) AS cnt" in normalized:
            captured["count_cutoff"] = params[0]
            return []
        if "metric_name IN" in normalized:
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(dashboard, "date", FixedDate)
    monkeypatch.setattr(dashboard, "_safe_query", fake_query)

    summary = dashboard._build_summary()

    expected_cutoff = date(2026, 3, 1)
    assert captured["discovery_cutoff"] == expected_cutoff
    assert captured["finding_cutoff"] == expected_cutoff
    assert captured["count_cutoff"] == expected_cutoff
    assert summary["summary_line"] == "Tracking 1 IPs"


def test_build_summary_loads_high_findings_even_after_promotion(monkeypatch):
    captured = {"finding_sql": None}

    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if "FROM topic_watchlist tw" in normalized:
            return [
                {
                    "id": 1,
                    "display_name": "Tracked Book",
                    "category": "Books",
                    "subcategory": None,
                    "status": "active",
                    "last_seen_at": None,
                }
            ]
        if "FROM topic_score" in normalized and "WITH latest AS" in normalized:
            return []
        if "COUNT(DISTINCT source)" in normalized:
            return []
        if "FROM discovery_alert da" in normalized:
            return []
        if "corroboration->'ai_digest'->>'summary' AS ai_digest" in normalized:
            captured["finding_sql"] = normalized
            return [
                {
                    "id": 99,
                    "source": "kindle",
                    "subject_title": "Hot Book",
                    "subject_author": "A. Author",
                    "corroboration_score": 82,
                    "triage_status": "high",
                    "triage_reasons": ["Reddit 20 posts"],
                    "improvement": 1.2,
                    "detected_date": date(2026, 3, 20),
                    "topic_id": 5,
                    "ai_digest": "Strong surge across platforms.",
                    "asin": "B000TEST",
                    "group_ids": None,
                    "book_title": None,
                }
            ]
        if "SELECT triage_status, COUNT(*) AS cnt" in normalized:
            return [{"triage_status": "high", "cnt": 1}]
        if "metric_name IN" in normalized:
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)

    summary = dashboard._build_summary()

    assert summary["agent_findings"][0]["subject_title"] == "Hot Book"
    assert "1 high-confidence finding" in summary["summary_line"]
    assert "status = 'new'" not in captured["finding_sql"]
