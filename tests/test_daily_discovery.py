from datetime import date

from jobs import daily_discovery


def _normalize_sql(sql: str) -> str:
    return " ".join(sql.split())


def test_run_triage_phase_uses_30_day_window(monkeypatch):
    captured = {}

    def fake_triage_pending_alerts(days_back):
        captured["days_back"] = days_back
        return {"high": 1, "medium": 2, "noise": 3}

    monkeypatch.setattr(
        "engine.triage.triage_pending_alerts",
        fake_triage_pending_alerts,
    )

    payload = daily_discovery.run_triage_phase()

    assert captured["days_back"] == 30
    assert payload == {"triaged": {"high": 1, "medium": 2, "noise": 3}}


def test_run_tiktok_discovery_phase_persists_tiktok_book_alerts(monkeypatch):
    captured = {}
    discoveries = [object(), object()]
    spiking = [{"book_title": "Skybound"}]

    class FakeTikTokSource:
        def discover(self):
            return discoveries

    monkeypatch.setattr(daily_discovery, "TikTokSource", FakeTikTokSource)
    monkeypatch.setattr(
        daily_discovery,
        "store_discoveries",
        lambda rows: captured.setdefault("discoveries", rows),
    )

    def fake_detect_spiking_books(as_of_date=None, store_alerts=False):
        captured["spiking_call"] = {
            "as_of_date": as_of_date,
            "store_alerts": store_alerts,
        }
        return spiking

    monkeypatch.setattr(
        "engine.tiktok_book_detector.detect_spiking_books",
        fake_detect_spiking_books,
    )

    payload = daily_discovery.run_tiktok_discovery_phase(date(2026, 3, 17))

    assert captured["discoveries"] == discoveries
    assert captured["spiking_call"] == {
        "as_of_date": date(2026, 3, 17),
        "store_alerts": True,
    }
    assert payload == {"count": 2, "book_alerts": 1}


def test_run_measurement_phase_gates_sources_by_backing_config_and_tracking(
    monkeypatch,
):
    topics = [
        {
            "id": 1,
            "slug": "plain-topic",
            "aliases": [],
            "source_config": {},
        },
        {
            "id": 2,
            "slug": "configured-topic",
            "aliases": ["configured alias"],
            "source_config": {
                "goodreads": {"book_id": "123"},
                "arctic_shift": {"subreddits": ["Fantasy"]},
            },
        },
    ]
    monkeypatch.setattr(daily_discovery, "get_active_topics", lambda: topics)
    monkeypatch.setattr(daily_discovery, "store_metrics", lambda metrics: None)

    def fake_query(sql, params=None):
        normalized = _normalize_sql(sql)
        if "FROM kindle_category" in normalized:
            return [{"topic_id": 2}]
        if "FROM reddit_community" in normalized:
            return []
        if "FROM tiktok_hashtag_group" in normalized:
            return []
        if "FROM instagram_hashtag_group" in normalized:
            return []
        raise AssertionError(sql)

    monkeypatch.setattr(daily_discovery, "execute_query", fake_query)

    calls = []

    def source_factory(source_name):
        class FakeSource:
            def measure(self, topic_id, topic_slug, aliases):
                calls.append((source_name, topic_id, topic_slug, tuple(aliases)))
                return []

        return FakeSource

    source_names = {
        "GoogleTrendsSource": "google_trends",
        "RedditSource": "reddit",
        "AO3Source": "ao3",
        "GoodreadsSource": "goodreads",
        "KeepaBsrSource": "keepa",
        "ThreadsSource": "threads",
        "KindleSource": "kindle",
        "WikipediaSource": "wikipedia",
        "BlueskySource": "bluesky",
        "TumblrSource": "tumblr",
        "OpenLibrarySource": "openlibrary",
        "TikTokSource": "tiktok",
        "InstagramSource": "instagram",
        "ArcticShiftSource": "arctic_shift",
        "TMDBSource": "tmdb",
        "GoogleBooksSource": "google_books",
    }
    for attr_name, source_name in source_names.items():
        monkeypatch.setattr(
            daily_discovery,
            attr_name,
            source_factory(source_name),
        )

    payload = daily_discovery.run_measurement_phase(quick=False)

    assert payload["topics_measured"] == 2

    assert ("google_trends", 1, "plain-topic", ()) in calls
    assert ("google_trends", 2, "configured-topic", ("configured alias",)) in calls

    assert ("kindle", 1, "plain-topic", ()) not in calls
    assert ("kindle", 2, "configured-topic", ("configured alias",)) in calls

    assert ("arctic_shift", 1, "plain-topic", ()) not in calls
    assert ("arctic_shift", 2, "configured-topic", ("configured alias",)) in calls

    assert ("goodreads", 1, "plain-topic", ()) not in calls
    assert ("goodreads", 2, "configured-topic", ("configured alias",)) in calls

    assert ("reddit", 1, "plain-topic", ()) not in calls
    assert ("reddit", 2, "configured-topic", ("configured alias",)) not in calls
