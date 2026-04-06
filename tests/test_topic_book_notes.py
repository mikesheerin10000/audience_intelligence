from datetime import date, datetime, timezone

from fastapi.testclient import TestClient

from api.app import app
from api.routes import topics as topics_route

client = TestClient(app)


def test_topic_detail_includes_book_note_for_primary_asin_from_dict(monkeypatch):
    note_updated_at = datetime(2026, 3, 14, 18, 0, tzinfo=timezone.utc)

    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if "FROM topic" in sql:
            return [
                {
                    "id": 3380,
                    "slug": "fourth-wing",
                    "display_name": "Fourth Wing",
                    "description": None,
                    "category": "Books",
                    "subcategory": None,
                    "tags": None,
                    "status": "active",
                    "source_config": {
                        "keepa": {
                            "asins": {
                                "B000SECOND": "Secondary",
                                "A000FIRST": "Primary",
                            }
                        }
                    },
                    "first_detected": datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc),
                    "updated_at": datetime(2026, 3, 14, 12, 0, tzinfo=timezone.utc),
                }
            ]
        if (
            "FROM signal_snapshot" in normalized
            and "GROUP BY source" in normalized
            and "COUNT(*) AS source_count" in normalized
        ):
            assert params == [3380]
            return [{"source": "kindle", "source_count": 3}]
        if (
            "FROM signal_snapshot" in normalized
            and "DISTINCT ON (source, metric_name)" in normalized
        ):
            assert params == [
                3380,
                ["google_trends", "reddit", "wikipedia", "goodreads"],
            ]
            return []
        if "FROM kindle_book" in sql:
            assert params == ["A000FIRST"]
            return [
                {
                    "note": "Prioritize adaptation chatter",
                    "note_updated_at": note_updated_at,
                }
            ]
        if "FROM discovery_alert" in sql:
            assert params == [3380]
            return []
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(topics_route, "_safe_query", fake_query)

    response = client.get("/api/topics/3380")

    assert response.status_code == 200
    body = response.json()
    assert body["primary_asin"] == "A000FIRST"
    assert body["book_note"] == "Prioritize adaptation chatter"
    assert body["book_note_updated_at"] == note_updated_at.isoformat()


def test_topic_detail_returns_null_book_note_fields_without_kindle_asin(monkeypatch):
    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if "FROM topic" in sql:
            return [
                {
                    "id": 3380,
                    "slug": "fourth-wing",
                    "display_name": "Fourth Wing",
                    "description": None,
                    "category": "Books",
                    "subcategory": None,
                    "tags": None,
                    "status": "active",
                    "source_config": {"reddit": {"queries": ["fourth wing"]}},
                    "first_detected": datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc),
                    "updated_at": datetime(2026, 3, 14, 12, 0, tzinfo=timezone.utc),
                }
            ]
        if (
            "FROM signal_snapshot" in normalized
            and "GROUP BY source" in normalized
            and "COUNT(*) AS source_count" in normalized
        ):
            assert params == [3380]
            return [{"source": "kindle", "source_count": 3}]
        if (
            "FROM signal_snapshot" in normalized
            and "DISTINCT ON (source, metric_name)" in normalized
        ):
            assert params == [
                3380,
                ["google_trends", "reddit", "wikipedia", "goodreads"],
            ]
            return []
        if "FROM kindle_book" in sql:
            raise AssertionError(
                "topic without a keepa asin should not query kindle_book"
            )
        if "FROM discovery_alert" in sql:
            assert params == [3380]
            return []
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(topics_route, "_safe_query", fake_query)

    response = client.get("/api/topics/3380")

    assert response.status_code == 200
    body = response.json()
    assert body["primary_asin"] is None
    assert body["book_note"] is None
    assert body["book_note_updated_at"] is None
    assert body["web_intel_alert_id"] is None
    assert body["web_intel_summary"] is None
    assert body["ai_digest"] is None


def test_topic_metrics_prefers_tiktok_keyword_daily_over_mixed_signal_snapshot_rows(
    monkeypatch,
):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 3, 30)

    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if (
            "FROM signal_snapshot" in normalized
            and "ORDER BY snapshot_date ASC" in normalized
        ):
            assert params == [3701, date(2025, 12, 30)]
            return [
                {
                    "source": "tiktok",
                    "metric_name": "posts_per_day",
                    "snapshot_date": "2026-03-26",
                    "metric_value": 90,
                    "metadata": {},
                },
                {
                    "source": "tiktok",
                    "metric_name": "avg_views",
                    "snapshot_date": "2026-03-26",
                    "metric_value": 5941.274,
                    "metadata": {},
                },
                {
                    "source": "tiktok",
                    "metric_name": "unique_creators",
                    "snapshot_date": "2026-03-26",
                    "metric_value": 80,
                    "metadata": {},
                },
                {
                    "source": "kindle",
                    "metric_name": "bsr_A000FIRST",
                    "snapshot_date": "2026-03-26",
                    "metric_value": 115,
                    "metadata": {"asin": "A000FIRST"},
                },
            ]
        if (
            "FROM tiktok_keyword_daily" in normalized
            and "GROUP BY snapshot_date" in normalized
        ):
            assert params == [3701, date(2025, 12, 30)]
            return [
                {
                    "snapshot_date": "2026-03-24",
                    "keywords": ["Rare Blend"],
                    "post_count": 2,
                    "avg_views": 19291.5,
                    "unique_creators": 2,
                },
                {
                    "snapshot_date": "2026-03-25",
                    "keywords": ["Rare Blend"],
                    "post_count": 2,
                    "avg_views": 6208.5,
                    "unique_creators": 2,
                },
            ]
        if (
            "SELECT snapshot_date, COALESCE(top_posts, '[]'::jsonb) as top_posts"
            in normalized
        ):
            assert params == [3701]
            return [
                {
                    "snapshot_date": date(2026, 3, 24),
                    "top_posts": [
                        {
                            "id": "good-24",
                            "author": "auth.michellenaomimosley",
                            "desc": "Rare Blend by Michelle Naomi Mosley is in KU now.",
                            "views": 2000,
                            "likes": 120,
                        }
                    ],
                },
                {
                    "snapshot_date": date(2026, 3, 25),
                    "top_posts": [
                        {
                            "id": "good-25",
                            "author": "auth.michellenaomimosley",
                            "desc": "Rare Blend by Michelle Naomi Mosley is trending.",
                            "views": 1800,
                            "likes": 90,
                        }
                    ],
                },
            ]
        if "LEFT JOIN tiktok_book_mention bm ON bm.topic_id = t.id" in normalized:
            assert params == [3701]
            return [
                {
                    "display_name": "Rare Blend",
                    "book_author": "Michelle Naomi Mosley",
                }
            ]
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(topics_route, "date", FixedDate)
    monkeypatch.setattr(topics_route, "_safe_query", fake_query)

    response = client.get("/api/topics/3701/metrics?days=90")

    assert response.status_code == 200
    items = response.json()["items"]
    tiktok_rows = [row for row in items if row["source"] == "tiktok"]
    assert tiktok_rows == [
        {
            "source": "tiktok",
            "metric_name": "posts_per_day",
            "snapshot_date": "2026-03-24",
            "metric_value": 2.0,
            "metadata": {
                "keywords": ["Rare Blend"],
                "source_api": "ensembledata_keyword_search",
            },
        },
        {
            "source": "tiktok",
            "metric_name": "avg_views",
            "snapshot_date": "2026-03-24",
            "metric_value": 19291.5,
            "metadata": {
                "keywords": ["Rare Blend"],
                "source_api": "ensembledata_keyword_search",
            },
        },
        {
            "source": "tiktok",
            "metric_name": "unique_creators",
            "snapshot_date": "2026-03-24",
            "metric_value": 2.0,
            "metadata": {
                "keywords": ["Rare Blend"],
                "source_api": "ensembledata_keyword_search",
            },
        },
        {
            "source": "tiktok",
            "metric_name": "posts_per_day",
            "snapshot_date": "2026-03-25",
            "metric_value": 2.0,
            "metadata": {
                "keywords": ["Rare Blend"],
                "source_api": "ensembledata_keyword_search",
            },
        },
        {
            "source": "tiktok",
            "metric_name": "avg_views",
            "snapshot_date": "2026-03-25",
            "metric_value": 6208.5,
            "metadata": {
                "keywords": ["Rare Blend"],
                "source_api": "ensembledata_keyword_search",
            },
        },
        {
            "source": "tiktok",
            "metric_name": "unique_creators",
            "snapshot_date": "2026-03-25",
            "metric_value": 2.0,
            "metadata": {
                "keywords": ["Rare Blend"],
                "source_api": "ensembledata_keyword_search",
            },
        },
    ]
    assert [row for row in items if row["source"] == "kindle"] == [
        {
            "source": "kindle",
            "metric_name": "bsr_A000FIRST",
            "snapshot_date": "2026-03-26",
            "metric_value": 115,
            "metadata": {"asin": "A000FIRST"},
        }
    ]


def test_topic_latest_signals_prefers_latest_tiktok_keyword_snapshot(monkeypatch):
    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if (
            "FROM signal_snapshot" in normalized
            and "ORDER BY source, metric_name, snapshot_date DESC" in normalized
        ):
            assert params == [3701]
            return [
                {
                    "source": "tiktok",
                    "metric_name": "posts_per_day",
                    "snapshot_date": "2026-03-26",
                    "metric_value": 90,
                    "metadata": {},
                },
                {
                    "source": "kindle",
                    "metric_name": "bsr_A000FIRST",
                    "snapshot_date": "2026-03-26",
                    "metric_value": 115,
                    "metadata": {"asin": "A000FIRST"},
                },
            ]
        if (
            "FROM tiktok_keyword_daily" in normalized
            and "GROUP BY snapshot_date" in normalized
        ):
            assert params == [3701]
            return [
                {
                    "snapshot_date": "2026-03-24",
                    "keywords": ["Rare Blend"],
                    "post_count": 2,
                    "avg_views": 19291.5,
                    "unique_creators": 2,
                },
                {
                    "snapshot_date": "2026-03-29",
                    "keywords": ["Rare Blend"],
                    "post_count": 2,
                    "avg_views": 18941.5,
                    "unique_creators": 2,
                },
            ]
        if (
            "SELECT snapshot_date, COALESCE(top_posts, '[]'::jsonb) as top_posts"
            in normalized
        ):
            assert params == [3701]
            return [
                {
                    "snapshot_date": date(2026, 3, 29),
                    "top_posts": [
                        {
                            "id": "good-29",
                            "author": "auth.michellenaomimosley",
                            "desc": "Rare Blend by Michelle Naomi Mosley is trending.",
                            "views": 1800,
                            "likes": 90,
                        }
                    ],
                }
            ]
        if "LEFT JOIN tiktok_book_mention bm ON bm.topic_id = t.id" in normalized:
            assert params == [3701]
            return [
                {
                    "display_name": "Rare Blend",
                    "book_author": "Michelle Naomi Mosley",
                }
            ]
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(topics_route, "_safe_query", fake_query)

    response = client.get("/api/topics/3701/latest-signals")

    assert response.status_code == 200
    items = response.json()["items"]
    assert [row for row in items if row["source"] == "tiktok"] == [
        {
            "source": "tiktok",
            "metric_name": "posts_per_day",
            "snapshot_date": "2026-03-29",
            "metric_value": 2.0,
            "metadata": {
                "keywords": ["Rare Blend"],
                "source_api": "ensembledata_keyword_search",
            },
        },
        {
            "source": "tiktok",
            "metric_name": "avg_views",
            "snapshot_date": "2026-03-29",
            "metric_value": 18941.5,
            "metadata": {
                "keywords": ["Rare Blend"],
                "source_api": "ensembledata_keyword_search",
            },
        },
        {
            "source": "tiktok",
            "metric_name": "unique_creators",
            "snapshot_date": "2026-03-29",
            "metric_value": 2.0,
            "metadata": {
                "keywords": ["Rare Blend"],
                "source_api": "ensembledata_keyword_search",
            },
        },
    ]
    assert [row for row in items if row["source"] == "kindle"] == [
        {
            "source": "kindle",
            "metric_name": "bsr_A000FIRST",
            "snapshot_date": "2026-03-26",
            "metric_value": 115,
            "metadata": {"asin": "A000FIRST"},
        }
    ]


def test_topic_metrics_zeroes_tiktok_posts_per_day_when_no_relevant_posts_remain(
    monkeypatch,
):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 3, 30)

    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if (
            "FROM signal_snapshot" in normalized
            and "ORDER BY snapshot_date ASC" in normalized
        ):
            assert params == [3701, date(2025, 12, 30)]
            return []
        if (
            "FROM tiktok_keyword_daily" in normalized
            and "GROUP BY snapshot_date" in normalized
        ):
            assert params == [3701, date(2025, 12, 30)]
            return [
                {
                    "snapshot_date": date(2026, 3, 29),
                    "keywords": ["Rare Blend"],
                    "post_count": 1,
                    "avg_views": 4489.0,
                    "unique_creators": 1,
                }
            ]
        if (
            "SELECT snapshot_date, COALESCE(top_posts, '[]'::jsonb) as top_posts"
            in normalized
        ):
            assert params == [3701]
            return [
                {
                    "snapshot_date": date(2026, 3, 29),
                    "top_posts": [
                        {
                            "id": "bad-1",
                            "author": "jennifer1winget1",
                            "desc": "She is a rare blend of beauty, confidence, and calm.",
                            "views": 4489,
                            "likes": 271,
                        }
                    ],
                }
            ]
        if "LEFT JOIN tiktok_book_mention bm ON bm.topic_id = t.id" in normalized:
            assert params == [3701]
            return [
                {
                    "display_name": "Rare Blend",
                    "book_author": "Michelle Naomi Mosley",
                }
            ]
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(topics_route, "date", FixedDate)
    monkeypatch.setattr(topics_route, "_safe_query", fake_query)

    response = client.get("/api/topics/3701/metrics?days=90")

    assert response.status_code == 200
    assert response.json()["items"] == [
        {
            "source": "tiktok",
            "metric_name": "posts_per_day",
            "snapshot_date": "2026-03-29",
            "metric_value": 0.0,
            "metadata": {
                "keywords": ["Rare Blend"],
                "source_api": "ensembledata_keyword_search",
            },
        },
        {
            "source": "tiktok",
            "metric_name": "avg_views",
            "snapshot_date": "2026-03-29",
            "metric_value": 4489.0,
            "metadata": {
                "keywords": ["Rare Blend"],
                "source_api": "ensembledata_keyword_search",
            },
        },
        {
            "source": "tiktok",
            "metric_name": "unique_creators",
            "snapshot_date": "2026-03-29",
            "metric_value": 1.0,
            "metadata": {
                "keywords": ["Rare Blend"],
                "source_api": "ensembledata_keyword_search",
            },
        },
    ]


def test_topic_metrics_skips_tiktok_context_queries_when_no_keyword_rows(monkeypatch):
    class FixedDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 3, 30)

    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if (
            "FROM signal_snapshot" in normalized
            and "ORDER BY snapshot_date ASC" in normalized
        ):
            assert params == [3701, date(2025, 12, 30)]
            return [
                {
                    "source": "kindle",
                    "metric_name": "bsr_A000FIRST",
                    "snapshot_date": "2026-03-26",
                    "metric_value": 115,
                    "metadata": {"asin": "A000FIRST"},
                }
            ]
        if (
            "FROM tiktok_keyword_daily" in normalized
            and "GROUP BY snapshot_date" in normalized
        ):
            assert params == [3701, date(2025, 12, 30)]
            return []
        if (
            "SELECT snapshot_date, COALESCE(top_posts, '[]'::jsonb) as top_posts"
            in normalized
        ):
            raise AssertionError(
                "should not query top_posts when there are no keyword rows"
            )
        if "LEFT JOIN tiktok_book_mention bm ON bm.topic_id = t.id" in normalized:
            raise AssertionError(
                "should not query match context when there are no keyword rows"
            )
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(topics_route, "date", FixedDate)
    monkeypatch.setattr(topics_route, "_safe_query", fake_query)

    response = client.get("/api/topics/3701/metrics?days=90")

    assert response.status_code == 200
    assert response.json()["items"] == [
        {
            "source": "kindle",
            "metric_name": "bsr_A000FIRST",
            "snapshot_date": "2026-03-26",
            "metric_value": 115,
            "metadata": {"asin": "A000FIRST"},
        }
    ]


def test_topic_detail_includes_linked_web_intel_summary(monkeypatch):
    note_updated_at = datetime(2026, 3, 14, 18, 0, tzinfo=timezone.utc)

    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if "FROM topic" in sql:
            return [
                {
                    "id": 3380,
                    "slug": "fourth-wing",
                    "display_name": "Fourth Wing",
                    "description": None,
                    "category": "Books",
                    "subcategory": None,
                    "tags": None,
                    "status": "active",
                    "source_config": {
                        "keepa": {
                            "asins": {
                                "A000FIRST": "Primary",
                            }
                        }
                    },
                    "first_detected": datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc),
                    "updated_at": datetime(2026, 3, 14, 12, 0, tzinfo=timezone.utc),
                }
            ]
        if (
            "FROM signal_snapshot" in normalized
            and "GROUP BY source" in normalized
            and "COUNT(*) AS source_count" in normalized
        ):
            assert params == [3380]
            return [{"source": "kindle", "source_count": 3}]
        if (
            "FROM signal_snapshot" in normalized
            and "DISTINCT ON (source, metric_name)" in normalized
        ):
            assert params == [
                3380,
                ["google_trends", "reddit", "wikipedia", "goodreads"],
            ]
            return []
        if "FROM kindle_book" in sql:
            return [
                {
                    "note": "Prioritize adaptation chatter",
                    "note_updated_at": note_updated_at,
                }
            ]
        if "FROM discovery_alert" in sql:
            assert params == [3380]
            return [
                {
                    "web_intel_alert_id": 24819,
                    "corroboration": {
                        "ai_digest": {
                            "summary": "Audience demand is building beyond romance-core readers."
                        },
                        "web_intel": {
                            "buzz_summary": "Trade coverage and reader chatter are both picking up."
                        },
                    },
                    "web_intel_summary": "Trade coverage and reader chatter are both picking up.",
                }
            ]
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(topics_route, "_safe_query", fake_query)

    response = client.get("/api/topics/3380")

    assert response.status_code == 200
    body = response.json()
    assert body["web_intel_alert_id"] == 24819
    assert body["ai_digest"] == (
        "Audience demand is building beyond romance-core readers."
    )
    assert body["web_intel_summary"] == (
        "Trade coverage and reader chatter are both picking up."
    )
