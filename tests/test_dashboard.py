from datetime import date
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api.app import app
from api.routes import dashboard
from api.services import kindle_books, kindle_categories

client = TestClient(app)


class FixedDashboardDate(date):
    @classmethod
    def today(cls):
        return cls(2026, 4, 1)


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
                "detected_date": date(2026, 3, 30),
                "topic_id": None,
                "alert_type": "spike",
                "triage_status": "high",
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
                    "detected_date": date(2026, 3, 31),
                    "topic_id": None,
                    "alert_type": "spike",
                    "triage_status": "high",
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
                "detected_date": date(2026, 3, 31),
                "topic_id": None,
                "alert_type": "spike",
                "triage_status": "high",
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
                "detected_date": date(2026, 3, 29),
                "topic_id": None,
                "alert_type": "spike",
                "triage_status": "high",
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
    monkeypatch.setattr(dashboard, "date", FixedDashboardDate)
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
    monkeypatch.setattr(dashboard, "date", FixedDashboardDate)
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


def test_build_summary_excludes_stale_tiktok_and_old_kindle_noise(monkeypatch):
    monkeypatch.setattr(dashboard, "date", FixedDashboardDate)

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
                    "id": 11,
                    "source": "tiktok_book",
                    "subject_title": "Fresh TikTok Hit",
                    "subject_author": None,
                    "spike_metric": "posts",
                    "improvement": 2.1,
                    "detected_date": date(2026, 3, 31),
                    "triage_status": "high",
                    "topic_id": None,
                    "alert_type": "spike",
                    "asin": None,
                    "group_ids": [11, 12],
                    "book_title": "Fresh TikTok Hit",
                },
                {
                    "id": 12,
                    "source": "kindle",
                    "subject_title": "Fresh Kindle Signal",
                    "subject_author": "A. Author",
                    "spike_metric": "bsr",
                    "improvement": 0.8,
                    "detected_date": date(2026, 3, 30),
                    "triage_status": "high",
                    "topic_id": None,
                    "alert_type": "spike",
                    "asin": "B000FRESH",
                    "group_ids": None,
                    "book_title": None,
                },
                {
                    "id": 13,
                    "source": "tiktok_book",
                    "subject_title": "Stale TikTok Hit",
                    "subject_author": None,
                    "spike_metric": "posts",
                    "improvement": 2.4,
                    "detected_date": date(2026, 3, 20),
                    "triage_status": "high",
                    "topic_id": None,
                    "alert_type": "spike",
                    "asin": None,
                    "group_ids": [11],
                    "book_title": "Stale TikTok Hit",
                },
                {
                    "id": 14,
                    "source": "kindle",
                    "subject_title": "Old Noise Kindle",
                    "subject_author": "B. Author",
                    "spike_metric": "bsr",
                    "improvement": 0.2,
                    "detected_date": date(2026, 3, 20),
                    "triage_status": "noise",
                    "topic_id": None,
                    "alert_type": "spike",
                    "asin": "B000NOISE",
                    "group_ids": None,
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

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)

    summary = dashboard._build_summary()

    assert [item["display_name"] for item in summary["new_discoveries"]] == [
        "Fresh TikTok Hit",
        "Fresh Kindle Signal",
    ]
    assert summary["new_alert_count"] == 2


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


def test_build_summary_carries_kindle_categories_into_findings_and_discoveries(
    monkeypatch,
):
    monkeypatch.setattr(dashboard, "date", FixedDashboardDate)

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
                    "id": 11,
                    "source": "kindle",
                    "subject_title": "Kindle Book",
                    "subject_author": "A. Author",
                    "spike_metric": "bsr",
                    "improvement": 0.8,
                    "detected_date": date(2026, 3, 30),
                    "topic_id": None,
                    "alert_type": "spike",
                    "triage_status": "high",
                    "asin": "B000TEST",
                    "group_ids": None,
                    "book_title": None,
                    "category": "Romantic Suspense",
                }
            ]
        if "corroboration->'ai_digest'->>'summary' AS ai_digest" in normalized:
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
                    "category": "Romantic Suspense",
                }
            ]
        if "SELECT triage_status, status, COUNT(*) AS cnt" in normalized:
            return [{"triage_status": "high", "status": "promoted", "cnt": 1}]
        if "metric_name IN" in normalized:
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)

    summary = dashboard._build_summary()

    assert summary["new_discoveries"][0]["category"] == "Romantic Suspense"
    assert summary["agent_findings"][0]["category"] == "Romantic Suspense"


def test_build_summary_excludes_seen_agent_findings_for_current_user(monkeypatch):
    monkeypatch.setattr(dashboard, "date", FixedDashboardDate)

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
            return [
                {
                    "id": 99,
                    "source": "kindle",
                    "subject_title": "Seen Book",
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
        if "FROM agent_finding_seen_state" in normalized:
            assert params == [[5], 7]
            return [
                {
                    "topic_id": 5,
                    "last_seen_alert_id": 99,
                    "last_seen_detected_date": date(2026, 3, 20),
                }
            ]
        if "SELECT triage_status, status, COUNT(*) AS cnt" in normalized:
            return [{"triage_status": "high", "status": "promoted", "cnt": 1}]
        if "metric_name IN" in normalized:
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)

    summary = dashboard._build_summary(user_id=7)

    assert summary["agent_findings"] == []
    assert summary["visible_high_alert_count"] == 0
    assert summary["high_alert_count"] == 1


def test_build_summary_normalizes_generic_kindle_categories_from_book_history(
    monkeypatch,
):
    monkeypatch.setattr(dashboard, "date", FixedDashboardDate)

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
                    "id": 11,
                    "source": "kindle",
                    "subject_title": "The Tenant",
                    "subject_author": "Freida McFadden",
                    "spike_metric": "bsr",
                    "improvement": 0.8,
                    "detected_date": date(2026, 3, 26),
                    "topic_id": None,
                    "alert_type": "spike",
                    "asin": "B0DQFK5WVD",
                    "book_id": 277,
                    "group_ids": None,
                    "book_title": None,
                    "category": "Kindle Store",
                }
            ]
        if "corroboration->'ai_digest'->>'summary' AS ai_digest" in normalized:
            return [
                {
                    "id": 99,
                    "source": "kindle",
                    "subject_title": "The Tenant",
                    "subject_author": "Freida McFadden",
                    "corroboration_score": 82,
                    "triage_status": "high",
                    "status": "promoted",
                    "triage_reasons": ["Reddit 20 posts"],
                    "improvement": 1.2,
                    "detected_date": date(2026, 3, 20),
                    "topic_id": 5,
                    "ai_digest": "Strong surge across platforms.",
                    "asin": "B0DQFK5WVD",
                    "book_id": 277,
                    "group_ids": None,
                    "book_title": None,
                    "category": "Kindle Store",
                }
            ]
        if "SELECT triage_status, status, COUNT(*) AS cnt" in normalized:
            return [{"triage_status": "high", "status": "promoted", "cnt": 1}]
        if "metric_name IN" in normalized:
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)
    monkeypatch.setattr(
        kindle_books,
        "_stored_display_categories_for_book_ids",
        lambda book_ids: {},
    )
    monkeypatch.setattr(
        kindle_categories,
        "_tracked_category_names_for_book_ids",
        lambda book_ids: {277: "Thrillers"},
    )

    summary = dashboard._build_summary()

    assert summary["new_discoveries"][0]["category"] == "Thrillers"
    assert summary["agent_findings"][0]["category"] == "Thrillers"


def test_build_summary_returns_seen_topic_when_newer_promoted_alert_arrives(
    monkeypatch,
):
    monkeypatch.setattr(dashboard, "date", FixedDashboardDate)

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
            return [
                {
                    "id": 100,
                    "source": "kindle",
                    "subject_title": "Seen Book",
                    "subject_author": "A. Author",
                    "corroboration_score": 85,
                    "triage_status": "high",
                    "status": "promoted",
                    "triage_reasons": ["Reddit 20 posts"],
                    "improvement": 1.3,
                    "detected_date": date(2026, 3, 22),
                    "topic_id": 5,
                    "ai_digest": "A newer alert after the prior inbox clear.",
                    "asin": "B000TEST",
                    "group_ids": None,
                    "book_title": None,
                }
            ]
        if "FROM agent_finding_seen_state" in normalized:
            return [
                {
                    "topic_id": 5,
                    "last_seen_alert_id": 99,
                    "last_seen_detected_date": date(2026, 3, 20),
                }
            ]
        if "SELECT triage_status, status, COUNT(*) AS cnt" in normalized:
            return [{"triage_status": "high", "status": "promoted", "cnt": 1}]
        if "metric_name IN" in normalized:
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)

    summary = dashboard._build_summary(user_id=7)

    assert [item["subject_title"] for item in summary["agent_findings"]] == [
        "Seen Book"
    ]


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


def test_build_summary_review_queue_dedupes_kindle_rows_by_asin(monkeypatch):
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
                        "subject_title": "Same Book",
                        "subject_author": "A. Author",
                        "corroboration_score": 60,
                        "triage_status": "medium",
                        "status": "new",
                        "triage_reasons": ["Older duplicate"],
                        "improvement": 0.7,
                        "detected_date": date(2026, 3, 18),
                        "topic_id": None,
                        "ai_digest": "Older row with higher score.",
                        "web_intel_summary": None,
                        "asin": "B000DUP",
                        "group_ids": None,
                        "book_title": None,
                        "triage_source_scores": {"google_trends": 9.0},
                    },
                    {
                        "id": 102,
                        "source": "kindle",
                        "subject_title": "Same Book",
                        "subject_author": "A. Author",
                        "corroboration_score": 58,
                        "triage_status": "medium",
                        "status": "new",
                        "triage_reasons": ["Needs confirmation"],
                        "improvement": 0.8,
                        "detected_date": date(2026, 3, 21),
                        "topic_id": None,
                        "ai_digest": "Most recent row.",
                        "web_intel_summary": None,
                        "asin": "B000DUP",
                        "group_ids": None,
                        "book_title": None,
                        "triage_source_scores": {"google_trends": 8.0},
                    },
                    {
                        "id": 103,
                        "source": "kindle",
                        "subject_title": "Same Book",
                        "subject_author": "A. Author",
                        "corroboration_score": 55,
                        "triage_status": "medium",
                        "status": "new",
                        "triage_reasons": ["Different ASIN"],
                        "improvement": 0.6,
                        "detected_date": date(2026, 3, 20),
                        "topic_id": None,
                        "ai_digest": "Separate book.",
                        "web_intel_summary": None,
                        "asin": "B000OTHER",
                        "group_ids": None,
                        "book_title": None,
                        "triage_source_scores": {"google_trends": 7.0},
                    },
                    {
                        "id": 104,
                        "source": "tiktok_book",
                        "subject_title": "Different Source",
                        "subject_author": "B. Author",
                        "corroboration_score": 54,
                        "triage_status": "medium",
                        "status": "new",
                        "triage_reasons": ["Cross-platform chatter"],
                        "improvement": 0.6,
                        "detected_date": date(2026, 3, 20),
                        "topic_id": None,
                        "ai_digest": "Keep me.",
                        "web_intel_summary": None,
                        "asin": None,
                        "group_ids": [11],
                        "book_title": "Different Source",
                        "triage_source_scores": {"reddit": 4.0},
                    },
                ]
            return []
        if "SELECT triage_status, status, COUNT(*) AS cnt" in normalized:
            return [
                {"triage_status": "medium", "status": "new", "cnt": 4},
            ]
        if "metric_name IN" in normalized:
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)

    summary = dashboard._build_summary()

    ids = [item["id"] for item in summary["review_queue"]]
    assert ids == [102, 103, 104]
    assert summary["review_alert_count"] == 3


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


def test_cached_prunes_expired_entries_when_setting_new_value(monkeypatch):
    original_cache = dashboard._cache.copy()
    original_max = getattr(dashboard, "_CACHE_MAX_KEYS", None)
    dashboard._cache.clear()
    dashboard._cache.update(
        {
            "dashboard_summary:stale": (10.0, {"old": True}),
            "dashboard_summary:fresh": (95.0, {"fresh": True}),
        }
    )

    times = iter([100.0, 100.0, 100.0])
    monkeypatch.setattr(dashboard.time, "monotonic", lambda: next(times))
    monkeypatch.setattr(dashboard, "_CACHE_MAX_KEYS", 8, raising=False)

    result = dashboard._cached("dashboard_summary:new", 30, lambda: {"new": True})

    assert result == {"new": True}
    assert "dashboard_summary:stale" not in dashboard._cache
    assert "dashboard_summary:fresh" in dashboard._cache
    assert "dashboard_summary:new" in dashboard._cache

    dashboard._cache.clear()
    dashboard._cache.update(original_cache)
    if original_max is not None:
        monkeypatch.setattr(dashboard, "_CACHE_MAX_KEYS", original_max, raising=False)


def test_cached_evicts_oldest_entry_when_cache_reaches_max(monkeypatch):
    original_cache = dashboard._cache.copy()
    original_max = getattr(dashboard, "_CACHE_MAX_KEYS", None)
    dashboard._cache.clear()
    dashboard._cache.update(
        {
            "dashboard_summary:1": (10.0, {"id": 1}),
            "dashboard_summary:2": (20.0, {"id": 2}),
        }
    )

    times = iter([25.0, 25.0, 25.0])
    monkeypatch.setattr(dashboard.time, "monotonic", lambda: next(times))
    monkeypatch.setattr(dashboard, "_CACHE_MAX_KEYS", 2, raising=False)

    result = dashboard._cached("dashboard_summary:3", 30, lambda: {"id": 3})

    assert result == {"id": 3}
    assert "dashboard_summary:1" not in dashboard._cache
    assert "dashboard_summary:2" in dashboard._cache
    assert "dashboard_summary:3" in dashboard._cache

    dashboard._cache.clear()
    dashboard._cache.update(original_cache)
    if original_max is not None:
        monkeypatch.setattr(dashboard, "_CACHE_MAX_KEYS", original_max, raising=False)


def test_mark_agent_findings_seen_upserts_current_user_state(monkeypatch):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 4, 1)

    captured = {"writes": [], "invalidated": 0}

    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if (
            "WHERE topic_id = ANY(%s)" in normalized
            and "status = 'promoted'" in normalized
        ):
            assert params == [[5], date(2026, 3, 2)]
            return [{"id": 99, "topic_id": 5, "detected_date": date(2026, 3, 20)}]
        if "SELECT id, topic_id, detected_date FROM discovery_alert" in normalized:
            assert params == [[99]]
            return [{"id": 99, "topic_id": 5, "detected_date": date(2026, 3, 20)}]
        if "FROM agent_finding_seen_state" in normalized:
            assert params == [[5], 7]
            return [
                {
                    "topic_id": 5,
                    "last_seen_alert_id": 77,
                    "last_seen_detected_date": date(2026, 3, 19),
                }
            ]
        raise AssertionError(sql)

    def fake_transaction(writes):
        captured["writes"].append(
            [(_normalize_sql(sql), params) for sql, params in writes]
        )

    monkeypatch.setattr(dashboard, "date", FixedDate)
    monkeypatch.setattr(dashboard, "_safe_query", fake_query)
    monkeypatch.setattr(dashboard, "_safe_transaction", fake_transaction)
    monkeypatch.setattr(
        dashboard,
        "_invalidate_dashboard_cache",
        lambda: captured.__setitem__("invalidated", captured["invalidated"] + 1),
    )

    request = SimpleNamespace(state=SimpleNamespace(current_user={"id": 7}))
    response = dashboard.mark_agent_findings_seen(
        dashboard.AgentFindingSeenUpdate(alert_ids=[99]),
        request,
    )

    assert response == {
        "ok": True,
        "items": [
            {
                "alert_id": 99,
                "topic_id": 5,
                "previous_last_seen_alert_id": 77,
                "previous_last_seen_detected_date": "2026-03-19",
            }
        ],
    }
    assert captured["writes"] == [
        [
            (
                "INSERT INTO agent_finding_seen_state (user_id, topic_id, last_seen_alert_id, last_seen_detected_date) VALUES (%s, %s, %s, %s) ON CONFLICT (user_id, topic_id) DO UPDATE SET last_seen_alert_id = EXCLUDED.last_seen_alert_id, last_seen_detected_date = EXCLUDED.last_seen_detected_date, updated_at = NOW()",
                [7, 5, 99, date(2026, 3, 20)],
            )
        ]
    ]
    assert captured["invalidated"] == 1


def test_mark_agent_findings_seen_uses_newest_promoted_alert_for_topic(monkeypatch):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 4, 1)

    captured = {"writes": [], "invalidated": 0}

    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if (
            "WHERE topic_id = ANY(%s)" in normalized
            and "status = 'promoted'" in normalized
        ):
            assert params == [[5], date(2026, 3, 2)]
            return [
                {"id": 100, "topic_id": 5, "detected_date": date(2026, 3, 22)},
                {"id": 99, "topic_id": 5, "detected_date": date(2026, 3, 20)},
            ]
        if "SELECT id, topic_id, detected_date FROM discovery_alert" in normalized:
            assert params == [[99]]
            return [{"id": 99, "topic_id": 5, "detected_date": date(2026, 3, 20)}]
        if "FROM agent_finding_seen_state" in normalized:
            assert params == [[5], 7]
            return [
                {
                    "topic_id": 5,
                    "last_seen_alert_id": 77,
                    "last_seen_detected_date": date(2026, 3, 19),
                }
            ]
        raise AssertionError(sql)

    def fake_transaction(writes):
        captured["writes"].append(
            [(_normalize_sql(sql), params) for sql, params in writes]
        )

    monkeypatch.setattr(dashboard, "date", FixedDate)
    monkeypatch.setattr(dashboard, "_safe_query", fake_query)
    monkeypatch.setattr(dashboard, "_safe_transaction", fake_transaction)
    monkeypatch.setattr(
        dashboard,
        "_invalidate_dashboard_cache",
        lambda: captured.__setitem__("invalidated", captured["invalidated"] + 1),
    )

    request = SimpleNamespace(state=SimpleNamespace(current_user={"id": 7}))
    response = dashboard.mark_agent_findings_seen(
        dashboard.AgentFindingSeenUpdate(alert_ids=[99]),
        request,
    )

    assert response == {
        "ok": True,
        "items": [
            {
                "alert_id": 100,
                "topic_id": 5,
                "previous_last_seen_alert_id": 77,
                "previous_last_seen_detected_date": "2026-03-19",
            }
        ],
    }
    assert captured["writes"] == [
        [
            (
                "INSERT INTO agent_finding_seen_state (user_id, topic_id, last_seen_alert_id, last_seen_detected_date) VALUES (%s, %s, %s, %s) ON CONFLICT (user_id, topic_id) DO UPDATE SET last_seen_alert_id = EXCLUDED.last_seen_alert_id, last_seen_detected_date = EXCLUDED.last_seen_detected_date, updated_at = NOW()",
                [7, 5, 100, date(2026, 3, 22)],
            )
        ]
    ]
    assert captured["invalidated"] == 1


def test_undo_agent_findings_seen_restores_previous_state(monkeypatch):
    captured = {"writes": [], "invalidated": 0}

    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if "FROM agent_finding_seen_state" in normalized:
            assert params == [[5], 7]
            return [
                {
                    "topic_id": 5,
                    "last_seen_alert_id": 99,
                    "last_seen_detected_date": date(2026, 3, 20),
                }
            ]
        raise AssertionError(sql)

    def fake_transaction(writes):
        captured["writes"].append(
            [(_normalize_sql(sql), params) for sql, params in writes]
        )

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)
    monkeypatch.setattr(dashboard, "_safe_transaction", fake_transaction)
    monkeypatch.setattr(
        dashboard,
        "_invalidate_dashboard_cache",
        lambda: captured.__setitem__("invalidated", captured["invalidated"] + 1),
    )

    request = SimpleNamespace(state=SimpleNamespace(current_user={"id": 7}))
    response = dashboard.undo_agent_findings_seen(
        dashboard.AgentFindingSeenUndoRequest(
            items=[
                dashboard.AgentFindingSeenUndoItem(
                    alert_id=99,
                    topic_id=5,
                    previous_last_seen_alert_id=77,
                    previous_last_seen_detected_date=date(2026, 3, 19),
                )
            ]
        ),
        request,
    )

    assert response == {"ok": True}
    assert captured["writes"] == [
        [
            (
                "INSERT INTO agent_finding_seen_state (user_id, topic_id, last_seen_alert_id, last_seen_detected_date) VALUES (%s, %s, %s, %s) ON CONFLICT (user_id, topic_id) DO UPDATE SET last_seen_alert_id = EXCLUDED.last_seen_alert_id, last_seen_detected_date = EXCLUDED.last_seen_detected_date, updated_at = NOW()",
                [7, 5, 77, date(2026, 3, 19)],
            )
        ]
    ]
    assert captured["invalidated"] == 1


def test_undo_agent_findings_seen_deletes_row_when_no_previous_state(monkeypatch):
    captured = {"writes": [], "invalidated": 0}

    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if "FROM agent_finding_seen_state" in normalized:
            assert params == [[5], 7]
            return [
                {
                    "topic_id": 5,
                    "last_seen_alert_id": 99,
                    "last_seen_detected_date": date(2026, 3, 20),
                }
            ]
        raise AssertionError(sql)

    def fake_transaction(writes):
        captured["writes"].append(
            [(_normalize_sql(sql), params) for sql, params in writes]
        )

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)
    monkeypatch.setattr(dashboard, "_safe_transaction", fake_transaction)
    monkeypatch.setattr(
        dashboard,
        "_invalidate_dashboard_cache",
        lambda: captured.__setitem__("invalidated", captured["invalidated"] + 1),
    )

    request = SimpleNamespace(state=SimpleNamespace(current_user={"id": 7}))
    response = dashboard.undo_agent_findings_seen(
        dashboard.AgentFindingSeenUndoRequest(
            items=[
                dashboard.AgentFindingSeenUndoItem(
                    alert_id=99,
                    topic_id=5,
                    previous_last_seen_alert_id=None,
                    previous_last_seen_detected_date=None,
                )
            ]
        ),
        request,
    )

    assert response == {"ok": True}
    assert captured["writes"] == [
        [
            (
                "DELETE FROM agent_finding_seen_state WHERE user_id = %s AND topic_id = %s",
                [7, 5],
            )
        ]
    ]
    assert captured["invalidated"] == 1


def test_undo_agent_findings_seen_rejects_stale_toast_when_state_changed(monkeypatch):
    captured = {"writes": [], "invalidated": 0}

    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if "FROM agent_finding_seen_state" in normalized:
            assert params == [[5], 7]
            return [
                {
                    "topic_id": 5,
                    "last_seen_alert_id": 100,
                    "last_seen_detected_date": date(2026, 3, 22),
                }
            ]
        raise AssertionError(sql)

    def fake_transaction(writes):
        captured["writes"].append(writes)

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)
    monkeypatch.setattr(dashboard, "_safe_transaction", fake_transaction)
    monkeypatch.setattr(
        dashboard,
        "_invalidate_dashboard_cache",
        lambda: captured.__setitem__("invalidated", captured["invalidated"] + 1),
    )

    request = SimpleNamespace(state=SimpleNamespace(current_user={"id": 7}))
    with pytest.raises(dashboard.HTTPException) as excinfo:
        dashboard.undo_agent_findings_seen(
            dashboard.AgentFindingSeenUndoRequest(
                items=[
                    dashboard.AgentFindingSeenUndoItem(
                        alert_id=99,
                        topic_id=5,
                        previous_last_seen_alert_id=77,
                        previous_last_seen_detected_date=date(2026, 3, 19),
                    )
                ]
            ),
            request,
        )

    assert excinfo.value.status_code == 409
    assert captured["writes"] == []
    assert captured["invalidated"] == 0
