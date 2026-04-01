from datetime import date

from fastapi.testclient import TestClient

from api.app import app
from api.routes import dashboard

client = TestClient(app)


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
                "detected_date": date(2026, 3, 31),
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
                    "detected_date": date(2026, 3, 30),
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
                "detected_date": date(2026, 3, 30),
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
    if "SELECT triage_status, status, COUNT(*) AS cnt" in normalized:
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
            "display_name": "Skybound",
            "headline": "Skybound (+210%)",
            "source": "tiktok_book",
            "signal_level": "Breakout signal",
            "asin": None,
            "group_ids": [11, 12],
            "book_title": "Skybound",
        },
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
        if "SELECT triage_status, status, COUNT(*) AS cnt" in normalized:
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


def test_build_summary_loads_promoted_findings_for_agent_findings(monkeypatch):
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
            if params[2] != ["promoted"]:
                return []
            return [
                {
                    "id": 99,
                    "source": "kindle",
                    "subject_title": "Hot Book",
                    "subject_author": "A. Author",
                    "corroboration_score": 82,
                    "triage_status": "high",
                    "status": "promoted",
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
        if "SELECT triage_status, status, COUNT(*) AS cnt" in normalized:
            return [{"triage_status": "high", "status": "promoted", "cnt": 1}]
        if "metric_name IN" in normalized:
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)

    summary = dashboard._build_summary()

    assert summary["agent_findings"][0]["subject_title"] == "Hot Book"
    assert summary["agent_findings"][0]["status"] == "promoted"
    assert "1 high-signal finding" in summary["summary_line"]
    assert "status = ANY" in captured["finding_sql"]


def test_build_summary_review_queue_includes_new_high_and_medium_alerts(monkeypatch):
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
            triage_statuses = params[0]
            statuses = params[2]
            if triage_statuses == ["high"] and statuses == ["promoted"]:
                return []
            if triage_statuses == ["high", "medium"] and statuses == ["new"]:
                return [
                    {
                        "id": 101,
                        "source": "kindle",
                        "subject_title": "High New",
                        "subject_author": "A. Author",
                        "corroboration_score": 70,
                        "triage_status": "high",
                        "status": "new",
                        "triage_reasons": ["Needs confirmation"],
                        "improvement": 0.9,
                        "detected_date": date(2026, 3, 21),
                        "topic_id": None,
                        "ai_digest": "Niche but real attention.",
                        "web_intel_summary": None,
                        "asin": "B000HIGH",
                        "group_ids": None,
                        "book_title": None,
                        "triage_source_scores": {"google_trends": 9.0},
                    },
                    {
                        "id": 102,
                        "source": "tiktok_book",
                        "subject_title": "Medium New",
                        "subject_author": "B. Author",
                        "corroboration_score": 54,
                        "triage_status": "medium",
                        "status": "new",
                        "triage_reasons": ["Early cross-platform chatter"],
                        "improvement": 0.6,
                        "detected_date": date(2026, 3, 20),
                        "topic_id": None,
                        "ai_digest": "Interesting, but not ready to promote.",
                        "web_intel_summary": None,
                        "asin": None,
                        "group_ids": [11],
                        "book_title": "Medium New",
                        "triage_source_scores": {"reddit": 4.0},
                    },
                ]
            return []
        if "SELECT triage_status, status, COUNT(*) AS cnt" in normalized:
            return [
                {"triage_status": "high", "status": "new", "cnt": 1},
                {"triage_status": "medium", "status": "new", "cnt": 1},
            ]
        if "metric_name IN" in normalized:
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)

    summary = dashboard._build_summary()

    titles = [item["subject_title"] for item in summary["review_queue"]]
    assert titles == ["High New", "Medium New"]
    assert all(item["status"] == "new" for item in summary["review_queue"])
    assert summary["review_alert_count"] == 2


def test_build_summary_includes_persisted_web_intel_summary(monkeypatch):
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
                    "status": "promoted",
                    "triage_reasons": ["Reddit 20 posts"],
                    "improvement": 1.2,
                    "detected_date": date(2026, 3, 20),
                    "topic_id": 5,
                    "ai_digest": "Strong surge across platforms.",
                    "web_intel_summary": "BookTok momentum and trade coverage are both climbing.",
                    "asin": "B000TEST",
                    "group_ids": None,
                    "book_title": None,
                }
            ]
        if "SELECT triage_status, status, COUNT(*) AS cnt" in normalized:
            return [{"triage_status": "high", "status": "promoted", "cnt": 1}]
        if "metric_name IN" in normalized:
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)

    summary = dashboard._build_summary()

    assert (
        "corroboration->'web_intel'->>'buzz_summary' AS web_intel_summary"
        in captured["finding_sql"]
    )
    assert summary["agent_findings"][0]["web_intel_summary"] == (
        "BookTok momentum and trade coverage are both climbing."
    )


def test_build_summary_dedupes_promoted_agent_findings(monkeypatch):
    captured = {"finding_sql": None, "finding_params": None}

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
            captured["finding_params"] = params
            rows = [
                {
                    "id": 100,
                    "source": "kindle",
                    "subject_title": "Duplicate Title",
                    "subject_author": "A. Author",
                    "corroboration_score": 88,
                    "triage_status": "high",
                    "status": "promoted",
                    "triage_reasons": ["Google Trends avg=70"],
                    "improvement": 1.4,
                    "detected_date": date(2026, 3, 20),
                    "topic_id": 5,
                    "ai_digest": "Strong surge across platforms.",
                    "web_intel_summary": None,
                    "asin": "B000DUP1",
                    "group_ids": None,
                    "book_title": None,
                    "triage_source_scores": {
                        "google_trends": 10.5,
                        "reddit": 5.0,
                        "origin_signal": 12.0,
                    },
                },
                {
                    "id": 101,
                    "source": "kindle",
                    "subject_title": "Duplicate Title",
                    "subject_author": "A. Author",
                    "corroboration_score": 83,
                    "triage_status": "high",
                    "status": "promoted",
                    "triage_reasons": ["Google Trends avg=65"],
                    "improvement": 1.1,
                    "detected_date": date(2026, 3, 18),
                    "topic_id": 6,
                    "ai_digest": "A weaker duplicate row.",
                    "web_intel_summary": None,
                    "asin": "B000DUP2",
                    "group_ids": None,
                    "book_title": None,
                    "triage_source_scores": {
                        "google_trends": 9.8,
                        "reddit": 4.0,
                        "origin_signal": 11.0,
                    },
                },
                {
                    "id": 102,
                    "source": "kindle",
                    "subject_title": "Press Driven",
                    "subject_author": "P. Author",
                    "corroboration_score": 92,
                    "triage_status": "high",
                    "status": "promoted",
                    "triage_reasons": ["News 5 matched articles across 4 outlets"],
                    "improvement": 1.6,
                    "detected_date": date(2026, 3, 20),
                    "topic_id": 7,
                    "ai_digest": "This is industry noise, not a cultural moment.",
                    "web_intel_summary": None,
                    "asin": "B000PRESS",
                    "group_ids": None,
                    "book_title": None,
                    "triage_source_scores": {
                        "serpapi_news": 16.0,
                        "serpapi_organic": 10.0,
                        "origin_signal": 12.0,
                    },
                },
            ]
            rows.extend(
                [
                    {
                        "id": 200 + index,
                        "source": "kindle",
                        "subject_title": f"Hot Book {index}",
                        "subject_author": "A. Author",
                        "corroboration_score": 90 - index,
                        "triage_status": "high",
                        "status": "promoted",
                        "triage_reasons": ["Google Trends avg=70"],
                        "improvement": 1.2,
                        "detected_date": date(2026, 3, 20),
                        "topic_id": 20 + index,
                        "ai_digest": "Strong surge across platforms.",
                        "web_intel_summary": None,
                        "asin": f"B000TEST{index}",
                        "group_ids": None,
                        "book_title": None,
                        "triage_source_scores": {
                            "google_trends": 10.5,
                            "reddit": 5.0,
                            "origin_signal": 12.0,
                        },
                    }
                    for index in range(20)
                ]
            )
            return rows
        if "SELECT triage_status, status, COUNT(*) AS cnt" in normalized:
            return [{"triage_status": "high", "status": "promoted", "cnt": 23}]
        if "metric_name IN" in normalized:
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)

    summary = dashboard._build_summary()

    titles = [item["subject_title"] for item in summary["agent_findings"]]
    assert len(summary["agent_findings"]) == 22
    assert summary["visible_high_alert_count"] == 22
    assert summary["high_alert_count"] == 23
    assert titles.count("Duplicate Title") == 1
    assert "Press Driven" in titles
    assert len(captured["finding_params"]) == 3
    assert "22 high-signal findings" in summary["summary_line"]


def test_dashboard_priority_only_uses_ranking_inputs_once_filtered():
    today = date(2026, 3, 31)
    base = {
        "corroboration_score": 81,
        "improvement": 1.1,
        "detected_date": date(2026, 3, 29),
    }

    low_signal_variant = {
        **base,
        "ai_digest": "This is background noise, not a cultural moment.",
        "triage_source_scores": {},
    }
    retained_variant = {
        **base,
        "ai_digest": "Strong surge across platforms.",
        "triage_source_scores": {"google_trends": 9.0},
    }

    assert dashboard._dashboard_priority(
        low_signal_variant, today
    ) == dashboard._dashboard_priority(retained_variant, today)


def test_curate_dashboard_discoveries_excludes_stale_tiktok_and_falls_back_after_noise():
    today = date(2026, 3, 31)
    discoveries = [
        {
            "id": 1,
            "source": "tiktok_book",
            "subject_title": "Stale Tok",
            "book_title": "Stale Tok",
            "group_ids": [11],
            "triage_status": "high",
            "improvement": 2.4,
            "detected_date": date(2026, 3, 18),
            "asin": None,
        },
        {
            "id": 2,
            "source": "kindle",
            "subject_title": "Noise Kindle",
            "book_title": None,
            "group_ids": None,
            "triage_status": "noise",
            "improvement": 0.2,
            "detected_date": date(2026, 3, 31),
            "asin": "B000NOISE",
        },
        {
            "id": 3,
            "source": "kindle",
            "subject_title": "Fresh Kindle",
            "book_title": None,
            "group_ids": None,
            "triage_status": "high",
            "improvement": 1.4,
            "detected_date": date(2026, 3, 31),
            "asin": "B000FRESH1",
        },
        {
            "id": 4,
            "source": "tiktok_book",
            "subject_title": "Fresh Tok",
            "book_title": "Fresh Tok",
            "group_ids": [11, 12],
            "triage_status": "high",
            "improvement": 1.9,
            "detected_date": date(2026, 3, 30),
            "asin": None,
        },
        {
            "id": 5,
            "source": "kindle",
            "subject_title": "Backup Kindle",
            "book_title": None,
            "group_ids": None,
            "triage_status": "medium",
            "improvement": 0.9,
            "detected_date": date(2026, 3, 29),
            "asin": "B000FRESH2",
        },
        {
            "id": 6,
            "source": "kindle",
            "subject_title": "Another Kindle",
            "book_title": None,
            "group_ids": None,
            "triage_status": "medium",
            "improvement": 0.8,
            "detected_date": date(2026, 3, 28),
            "asin": "B000FRESH3",
        },
        {
            "id": 7,
            "source": "kindle",
            "subject_title": "Last Kindle",
            "book_title": None,
            "group_ids": None,
            "triage_status": "new",
            "improvement": 0.7,
            "detected_date": date(2026, 3, 27),
            "asin": "B000FRESH4",
        },
    ]

    curated = dashboard._curate_dashboard_discoveries(discoveries, today=today)

    assert [item["subject_title"] for item in curated] == [
        "Fresh Tok",
        "Fresh Kindle",
        "Backup Kindle",
        "Another Kindle",
        "Last Kindle",
    ]


def test_curate_dashboard_discoveries_keeps_a_deterministic_capped_order():
    today = date(2026, 3, 31)
    discoveries = [
        {
            "id": 10,
            "source": "kindle",
            "subject_title": "Delta",
            "book_title": None,
            "group_ids": None,
            "triage_status": "medium",
            "improvement": 1.0,
            "detected_date": date(2026, 3, 30),
            "asin": "B000010",
        },
        {
            "id": 11,
            "source": "kindle",
            "subject_title": "Bravo",
            "book_title": None,
            "group_ids": None,
            "triage_status": "medium",
            "improvement": 1.0,
            "detected_date": date(2026, 3, 30),
            "asin": "B000011",
        },
        {
            "id": 12,
            "source": "kindle",
            "subject_title": "Alpha",
            "book_title": None,
            "group_ids": None,
            "triage_status": "medium",
            "improvement": 1.0,
            "detected_date": date(2026, 3, 30),
            "asin": "B000012",
        },
        {
            "id": 13,
            "source": "kindle",
            "subject_title": "Echo",
            "book_title": None,
            "group_ids": None,
            "triage_status": "medium",
            "improvement": 1.0,
            "detected_date": date(2026, 3, 30),
            "asin": "B000013",
        },
        {
            "id": 14,
            "source": "kindle",
            "subject_title": "Charlie",
            "book_title": None,
            "group_ids": None,
            "triage_status": "medium",
            "improvement": 1.0,
            "detected_date": date(2026, 3, 30),
            "asin": "B000014",
        },
        {
            "id": 15,
            "source": "kindle",
            "subject_title": "Foxtrot",
            "book_title": None,
            "group_ids": None,
            "triage_status": "medium",
            "improvement": 1.0,
            "detected_date": date(2026, 3, 30),
            "asin": "B000015",
        },
    ]

    curated = dashboard._curate_dashboard_discoveries(discoveries, today=today)

    assert [item["subject_title"] for item in curated] == [
        "Alpha",
        "Bravo",
        "Charlie",
        "Delta",
        "Echo",
    ]


def test_build_summary_counts_only_curated_discoveries(monkeypatch):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 3, 31)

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
            return [
                {
                    "id": 1,
                    "source": "tiktok_book",
                    "subject_title": "Stale Tok",
                    "subject_author": None,
                    "spike_metric": "posts",
                    "improvement": 2.2,
                    "detected_date": date(2026, 3, 18),
                    "topic_id": None,
                    "alert_type": "spike",
                    "asin": None,
                    "group_ids": [11],
                    "book_title": "Stale Tok",
                    "triage_status": "high",
                },
                {
                    "id": 2,
                    "source": "kindle",
                    "subject_title": "Noise Kindle",
                    "subject_author": None,
                    "spike_metric": "bsr",
                    "improvement": 0.1,
                    "detected_date": date(2026, 3, 31),
                    "topic_id": None,
                    "alert_type": "spike",
                    "asin": "B000NOISE",
                    "group_ids": None,
                    "book_title": None,
                    "triage_status": "noise",
                },
                {
                    "id": 3,
                    "source": "kindle",
                    "subject_title": "Fresh Kindle",
                    "subject_author": None,
                    "spike_metric": "bsr",
                    "improvement": 0.9,
                    "detected_date": date(2026, 3, 31),
                    "topic_id": None,
                    "alert_type": "spike",
                    "asin": "B000FRESH1",
                    "group_ids": None,
                    "book_title": None,
                    "triage_status": "high",
                },
                {
                    "id": 4,
                    "source": "tiktok_book",
                    "subject_title": "Fresh Tok",
                    "subject_author": None,
                    "spike_metric": "posts",
                    "improvement": 1.9,
                    "detected_date": date(2026, 3, 30),
                    "topic_id": None,
                    "alert_type": "spike",
                    "asin": None,
                    "group_ids": [11, 12],
                    "book_title": "Fresh Tok",
                    "triage_status": "high",
                },
                {
                    "id": 5,
                    "source": "kindle",
                    "subject_title": "Backup Kindle",
                    "subject_author": None,
                    "spike_metric": "bsr",
                    "improvement": 0.8,
                    "detected_date": date(2026, 3, 29),
                    "topic_id": None,
                    "alert_type": "spike",
                    "asin": "B000FRESH2",
                    "group_ids": None,
                    "book_title": None,
                    "triage_status": "medium",
                },
                {
                    "id": 6,
                    "source": "kindle",
                    "subject_title": "Another Kindle",
                    "subject_author": None,
                    "spike_metric": "bsr",
                    "improvement": 0.7,
                    "detected_date": date(2026, 3, 28),
                    "topic_id": None,
                    "alert_type": "spike",
                    "asin": "B000FRESH3",
                    "group_ids": None,
                    "book_title": None,
                    "triage_status": "medium",
                },
                {
                    "id": 7,
                    "source": "kindle",
                    "subject_title": "Last Kindle",
                    "subject_author": None,
                    "spike_metric": "bsr",
                    "improvement": 0.6,
                    "detected_date": date(2026, 3, 27),
                    "topic_id": None,
                    "alert_type": "spike",
                    "asin": "B000FRESH4",
                    "group_ids": None,
                    "book_title": None,
                    "triage_status": "new",
                },
            ]
        if "corroboration->'ai_digest'->>'summary' AS ai_digest" in normalized:
            return []
        if "SELECT triage_status, status, COUNT(*) AS cnt" in normalized:
            return []
        if "metric_name IN" in normalized:
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(dashboard, "date", FixedDate)
    monkeypatch.setattr(dashboard, "_safe_query", fake_query)

    summary = dashboard._build_summary()

    assert summary["new_alert_count"] == 5
    assert [item["display_name"] for item in summary["new_discoveries"]] == [
        "Fresh Tok",
        "Fresh Kindle",
        "Backup Kindle",
        "Another Kindle",
        "Last Kindle",
    ]
    assert summary["summary_line"].endswith("5 new alerts in the last 30 days")


def test_refresh_dashboard_finding_web_intel_persists_missing_summaries(monkeypatch):
    captured = {"writes": []}
    rows = {
        42: {
            "id": 42,
            "source": "kindle",
            "subject_title": "Fourth Wing",
            "subject_author": "Rebecca Yarros",
            "corroboration": {},
        },
        43: {
            "id": 43,
            "source": "tiktok_book",
            "subject_title": "Skybound",
            "subject_author": "N. Ray",
            "corroboration": {"web_intel": {"buzz_summary": "Already cached."}},
        },
        44: {
            "id": 44,
            "source": "instagram_group",
            "subject_title": "Ignore Me",
            "subject_author": None,
            "corroboration": {},
        },
    }

    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if "FROM discovery_alert" in normalized and "WHERE id = ANY(%s)" in normalized:
            return [rows[i] for i in params[0]]
        raise AssertionError(sql)

    def fake_write(sql, params=None):
        captured["writes"].append((sql, params))
        return []

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)
    monkeypatch.setattr(dashboard, "_safe_write", fake_write, raising=False)
    monkeypatch.setattr(
        dashboard,
        "_fetch_web_intel",
        lambda title, author: {
            "buzz_summary": f"{title} is breaking out.",
            "signal_strength": "strong",
        },
        raising=False,
    )

    response = client.post(
        "/api/dashboard/findings/web-intel",
        json={"alert_ids": [42, 43, 44]},
    )

    assert response.status_code == 200
    assert response.json()["items"] == [
        {
            "alert_id": 42,
            "status": "ready",
            "web_intel_summary": "Fourth Wing is breaking out.",
        },
        {
            "alert_id": 43,
            "status": "cached",
            "web_intel_summary": "Already cached.",
        },
        {
            "alert_id": 44,
            "status": "skipped",
            "web_intel_summary": None,
        },
    ]
    assert len(captured["writes"]) == 1
    sql, params = captured["writes"][0]
    assert "COALESCE(corroboration, '{}'::jsonb) || %s::jsonb" in _normalize_sql(sql)
    assert params == [
        '{"web_intel": {"buzz_summary": "Fourth Wing is breaking out.", "signal_strength": "strong"}}',
        42,
    ]


def test_refresh_dashboard_finding_web_intel_rejects_oversized_requests():
    response = client.post(
        "/api/dashboard/findings/web-intel",
        json={"alert_ids": list(range(1, 27))},
    )

    assert response.status_code == 422
