import json
from datetime import date

from scripts import backfill_tiktok_keywords as repair_mod


def test_repair_topic_keyword_rows_uses_relevant_posts_and_zeros_stale_days(
    monkeypatch,
):
    writes: list[tuple[str, tuple]] = []

    monkeypatch.setattr(
        repair_mod,
        "fetch_keyword_posts",
        lambda keyword, period="30": [
            {
                "id": "good-1",
                "createTime": "1774742400",
                "author": {"uniqueId": "reader1"},
                "desc": "The Way Love Feels by Katherina Maura",
                "stats": {
                    "playCount": 1200,
                    "diggCount": 120,
                    "shareCount": 12,
                    "commentCount": 8,
                },
            },
            {
                "id": "bad-1",
                "createTime": "1774656000",
                "author": {"uniqueId": "reader2"},
                "desc": "A totally different romance book",
                "stats": {
                    "playCount": 900,
                    "diggCount": 90,
                    "shareCount": 9,
                    "commentCount": 6,
                },
            },
        ],
    )
    monkeypatch.setattr(
        repair_mod,
        "filter_relevant_posts",
        lambda posts, title, author=None: [
            post for post in posts if str(post.get("id")) == "good-1"
        ],
    )

    def fake_query(sql, params=None):
        normalized = " ".join(sql.split())
        if "SELECT DISTINCT book_author" in normalized:
            return [{"book_author": "Katherina Maura"}]
        if "SELECT snapshot_date FROM tiktok_keyword_daily" in normalized:
            return [
                {"snapshot_date": date(2026, 3, 28)},
                {"snapshot_date": date(2026, 3, 29)},
            ]
        raise AssertionError(f"unexpected query: {sql}")

    monkeypatch.setattr(repair_mod, "execute_query", fake_query)
    monkeypatch.setattr(
        repair_mod,
        "execute_write",
        lambda sql, params=None: writes.append((sql, params)),
    )
    monkeypatch.setattr(repair_mod.time, "sleep", lambda _seconds: None)

    result = repair_mod.repair_topic_keyword_rows(
        3705,
        {"keywords": ["The Way Love Feels"], "label": "The Way Love Feels"},
        days_back=30,
        dry_run=False,
        today=date(2026, 3, 30),
    )

    assert result == {
        "topic_id": 3705,
        "fetched_posts": 2,
        "relevant_posts": 1,
        "days_written": 1,
        "days_zeroed": 1,
        "dry_run": False,
    }

    keyword_writes = [
        params for sql, params in writes if "INSERT INTO tiktok_keyword_daily" in sql
    ]
    assert keyword_writes == [
        (
            3705,
            "The Way Love Feels",
            0,
            0,
            0,
            0,
            0,
            0,
            0,
            0,
            date(2026, 3, 28),
            "[]",
        ),
        (
            3705,
            "The Way Love Feels",
            1,
            1200,
            120,
            12,
            8,
            1,
            1200.0,
            120.0,
            date(2026, 3, 29),
            json.dumps(
                [
                    {
                        "id": "good-1",
                        "author": "reader1",
                        "desc": "The Way Love Feels by Katherina Maura",
                        "views": 1200,
                        "likes": 120,
                    }
                ]
            ),
        ),
    ]


def test_load_author_from_db_returns_none_when_topic_has_multiple_authors(monkeypatch):
    monkeypatch.setattr(
        repair_mod,
        "execute_query",
        lambda sql, params=None: [
            {"book_author": "Author One"},
            {"book_author": "Author Two"},
        ],
    )

    assert repair_mod._load_author_from_db(3705) is None


def test_repair_topic_keyword_rows_skips_writes_when_all_fetches_rate_limit(
    monkeypatch,
):
    writes: list[tuple[str, tuple]] = []

    class FakeRateLimitError(Exception):
        def __init__(self):
            super().__init__((495, "Maximum requests limit reached for today.", 0))
            self.status_code = 495

    monkeypatch.setattr(
        repair_mod,
        "fetch_keyword_posts",
        lambda keyword, period="30": (_ for _ in ()).throw(FakeRateLimitError()),
    )
    monkeypatch.setattr(
        repair_mod,
        "execute_query",
        lambda sql, params=None: (
            [{"book_author": "Katherina Maura"}]
            if "SELECT DISTINCT book_author" in " ".join(sql.split())
            else [{"snapshot_date": date(2026, 3, 29)}]
        ),
    )
    monkeypatch.setattr(
        repair_mod,
        "execute_write",
        lambda sql, params=None: writes.append((sql, params)),
    )
    monkeypatch.setattr(repair_mod.time, "sleep", lambda _seconds: None)

    result = repair_mod.repair_topic_keyword_rows(
        3705,
        {"keywords": ["The Way Love Feels"], "label": "The Way Love Feels"},
        days_back=30,
        dry_run=False,
        today=date(2026, 3, 30),
    )

    assert result == {
        "topic_id": 3705,
        "fetched_posts": 0,
        "relevant_posts": 0,
        "days_written": 0,
        "days_zeroed": 0,
        "dry_run": False,
    }
    assert writes == []
