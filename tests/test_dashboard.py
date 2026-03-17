from datetime import date

from api.routes import dashboard


def _normalize_sql(sql: str) -> str:
    return " ".join(sql.split())


def test_build_summary_only_returns_kindle_discoveries_with_asin(monkeypatch):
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
                }
            ]
            if "da.source = 'kindle'" in normalized:
                return kindle_rows
            return [
                *kindle_rows,
                {
                    "id": 12,
                    "source": "tiktok",
                    "subject_title": "TikTok Group",
                    "subject_author": None,
                    "spike_metric": "posts",
                    "improvement": 2.1,
                    "detected_date": date(2026, 3, 15),
                    "topic_id": None,
                    "alert_type": "spike",
                    "asin": None,
                },
            ]
        if "metric_name IN" in normalized:
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)

    summary = dashboard._build_summary()

    assert summary["new_discoveries"] == [
        {
            "topic_id": None,
            "display_name": "Kindle Book",
            "headline": "Kindle Book (+80%)",
            "source": "kindle",
            "signal_level": "Early but rising",
            "asin": "B000TEST",
        }
    ]


def test_build_summary_counts_only_filtered_discoveries(monkeypatch):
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
                }
            ]
            if "da.source = 'kindle'" in normalized:
                return kindle_rows
            return [
                *kindle_rows,
                {
                    "id": 12,
                    "source": "tiktok",
                    "subject_title": "TikTok Group",
                    "subject_author": None,
                    "spike_metric": "posts",
                    "improvement": 2.1,
                    "detected_date": date(2026, 3, 15),
                    "topic_id": None,
                    "alert_type": "spike",
                    "asin": None,
                },
            ]
        if "metric_name IN" in normalized:
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(dashboard, "_safe_query", fake_query)

    summary = dashboard._build_summary()

    assert summary["new_alert_count"] == 1
    assert summary["summary_line"].endswith("1 new alerts this week")
