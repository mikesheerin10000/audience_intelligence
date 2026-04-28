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

    payload = daily_discovery.run_measurement_phase(existing_signals_only=False)

    assert payload["topics_considered"] == 2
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


def test_run_measurement_phase_skips_source_config_with_only_empty_values(monkeypatch):
    topics = [
        {
            "id": 1,
            "slug": "placeholder-topic",
            "aliases": [],
            "source_config": {
                "goodreads": {"book_id": None},
                "arctic_shift": {"subreddits": []},
            },
        }
    ]
    monkeypatch.setattr(daily_discovery, "get_active_topics", lambda: topics)
    monkeypatch.setattr(daily_discovery, "store_metrics", lambda metrics: None)
    monkeypatch.setattr(
        daily_discovery,
        "execute_query",
        lambda sql, params=None: [],
    )

    calls = []

    def source_factory(source_name):
        class FakeSource:
            def measure(self, topic_id, topic_slug, aliases):
                calls.append((source_name, topic_id, topic_slug, tuple(aliases)))
                return []

        return FakeSource

    monkeypatch.setattr(
        daily_discovery,
        "GoogleTrendsSource",
        source_factory("google_trends"),
    )
    monkeypatch.setattr(
        daily_discovery,
        "GoodreadsSource",
        source_factory("goodreads"),
    )
    monkeypatch.setattr(
        daily_discovery,
        "ArcticShiftSource",
        source_factory("arctic_shift"),
    )
    monkeypatch.setattr(
        daily_discovery,
        "RedditSource",
        source_factory("reddit"),
    )
    monkeypatch.setattr(daily_discovery, "AO3Source", source_factory("ao3"))
    monkeypatch.setattr(daily_discovery, "KeepaBsrSource", source_factory("keepa"))
    monkeypatch.setattr(daily_discovery, "ThreadsSource", source_factory("threads"))
    monkeypatch.setattr(daily_discovery, "KindleSource", source_factory("kindle"))
    monkeypatch.setattr(
        daily_discovery,
        "WikipediaSource",
        source_factory("wikipedia"),
    )
    monkeypatch.setattr(daily_discovery, "BlueskySource", source_factory("bluesky"))
    monkeypatch.setattr(daily_discovery, "TumblrSource", source_factory("tumblr"))
    monkeypatch.setattr(
        daily_discovery,
        "OpenLibrarySource",
        source_factory("openlibrary"),
    )
    monkeypatch.setattr(daily_discovery, "TikTokSource", source_factory("tiktok"))
    monkeypatch.setattr(
        daily_discovery,
        "InstagramSource",
        source_factory("instagram"),
    )
    monkeypatch.setattr(daily_discovery, "TMDBSource", source_factory("tmdb"))
    monkeypatch.setattr(
        daily_discovery,
        "GoogleBooksSource",
        source_factory("google_books"),
    )

    payload = daily_discovery.run_measurement_phase(existing_signals_only=False)

    assert payload["topics_considered"] == 1
    assert payload["topics_measured"] == 1

    assert ("google_trends", 1, "placeholder-topic", ()) in calls
    assert ("goodreads", 1, "placeholder-topic", ()) not in calls
    assert ("arctic_shift", 1, "placeholder-topic", ()) not in calls


def test_run_daily_pipeline_discovery_mode_runs_only_scout_phases(monkeypatch):
    calls: list[str] = []
    checkpoints: list[dict] = []

    monkeypatch.setattr(daily_discovery, "get_json_config", lambda _key: None)
    monkeypatch.setattr(
        daily_discovery,
        "set_json_config",
        lambda key, payload: checkpoints.append(
            {"key": key, "payload": payload.copy()}
        ),
    )
    monkeypatch.setattr(daily_discovery, "_cleanup_old_checkpoints", lambda: 0)
    monkeypatch.setattr(
        daily_discovery,
        "run_google_trends_discovery_phase",
        lambda: calls.append("google_trends") or {"count": 1},
    )
    monkeypatch.setattr(
        daily_discovery,
        "run_reddit_discovery_phase",
        lambda: calls.append("reddit") or {"count": 2},
    )
    monkeypatch.setattr(
        daily_discovery,
        "run_topic_resolution_phase",
        lambda: calls.append("topic_resolution") or {"resolved": 3},
    )
    monkeypatch.setattr(
        daily_discovery,
        "run_measurement_phase",
        lambda existing_signals_only: (
            calls.append(f"measurement:{existing_signals_only}")
            or {"topics_measured": 0}
        ),
    )
    monkeypatch.setattr(
        daily_discovery,
        "run_scoring_phase",
        lambda *args, **kwargs: calls.append("scoring") or {},
    )
    monkeypatch.setattr(
        daily_discovery,
        "run_triage_phase",
        lambda: calls.append("triage") or {"triaged": {}},
    )

    result = daily_discovery.run_daily_pipeline(
        target_date=date(2026, 4, 5),
        mode="discovery",
        force=True,
    )

    assert calls == ["google_trends", "reddit", "topic_resolution"]
    assert result["mode"] == "discovery"
    assert result["google_trends"]["status"] == "ok"
    assert result["reddit"]["status"] == "ok"
    assert result["topic_resolution"]["status"] == "ok"
    assert result["measurement"]["status"] == "skipped"
    assert result["scoring"]["status"] == "skipped"
    assert result["triage"]["status"] == "skipped"
    assert checkpoints[-1]["key"].endswith(":discovery")


def test_run_daily_pipeline_refresh_mode_runs_only_refresh_phases(monkeypatch):
    calls: list[str] = []
    recorded: list[tuple[str, dict]] = []

    monkeypatch.setattr(daily_discovery, "get_json_config", lambda _key: None)
    monkeypatch.setattr(daily_discovery, "set_json_config", lambda key, payload: None)
    monkeypatch.setattr(daily_discovery, "_cleanup_old_checkpoints", lambda: 0)
    monkeypatch.setattr(
        daily_discovery,
        "run_refresh_measurement_phase",
        lambda: calls.append("refresh_measurement") or {"topics_measured": 11},
    )
    monkeypatch.setattr(
        daily_discovery,
        "run_scoring_phase",
        lambda *args, **kwargs: calls.append("scoring") or {"topics_scored": 11},
    )
    monkeypatch.setattr(
        daily_discovery,
        "run_triage_phase",
        lambda: calls.append("triage") or {"triaged": {"high": 1}},
    )
    monkeypatch.setattr(
        daily_discovery,
        "run_google_trends_discovery_phase",
        lambda: calls.append("google_trends") or {"count": 1},
    )
    monkeypatch.setattr(
        daily_discovery,
        "run_reddit_discovery_phase",
        lambda: calls.append("reddit") or {"count": 1},
    )
    monkeypatch.setattr(
        daily_discovery,
        "record_nightly_job_success",
        lambda job, **kwargs: recorded.append((job, kwargs)),
    )

    result = daily_discovery.run_daily_pipeline(
        target_date=date(2026, 4, 5),
        mode="refresh",
        force=True,
    )

    assert calls == ["refresh_measurement", "scoring", "triage"]
    assert result["mode"] == "refresh"
    assert result["measurement"]["status"] == "ok"
    assert result["scoring"]["status"] == "ok"
    assert result["triage"]["status"] == "ok"
    assert result["google_trends"]["status"] == "skipped"
    assert result["reddit"]["status"] == "skipped"
    assert recorded == [
        (
            "refresh",
            {
                "target_date": date(2026, 4, 5),
                "result": {
                    "final_status": "complete",
                    "measurement": result["measurement"],
                    "scoring": result["scoring"],
                    "triage": result["triage"],
                },
            },
        )
    ]


def test_run_refresh_measurement_phase_uses_watchlist_topics(monkeypatch):
    captured: dict[str, object] = {}
    watchlist_topics = [{"id": 1, "slug": "watched", "aliases": []}]

    monkeypatch.setattr(
        daily_discovery,
        "get_watchlist_topics_with_signals",
        lambda: watchlist_topics,
    )
    monkeypatch.setattr(
        daily_discovery,
        "_measure_topics",
        lambda topics: (
            captured.update({"topics": topics}) or {"topics_measured": len(topics)}
        ),
    )

    payload = daily_discovery.run_refresh_measurement_phase()

    assert captured["topics"] == watchlist_topics
    assert payload == {"topics_measured": 1}


def test_run_scoring_phase_persists_progress_checkpoints(monkeypatch):
    saved: list[dict[str, object]] = []

    def fake_run_daily_scoring(score_date, progress_callback=None, **_kwargs):
        assert score_date == date(2026, 4, 5)
        assert progress_callback is not None
        progress_callback(
            {
                "stage": "computing",
                "topics_processed": 25,
                "topics_total": 100,
            }
        )
        progress_callback(
            {
                "stage": "saving",
                "topics_processed": 100,
                "topics_total": 100,
                "topics_saved": 50,
            }
        )
        return [
            {"topic_id": 1},
            {"topic_id": 2},
        ]

    def fake_save_checkpoint(checkpoint_key, checkpoint, results, status):
        saved.append(
            {
                "checkpoint_key": checkpoint_key,
                "status": status,
                "scoring": dict(results["scoring"]),
            }
        )

    monkeypatch.setattr(
        daily_discovery.cross_platform, "run_daily_scoring", fake_run_daily_scoring
    )
    monkeypatch.setattr(daily_discovery, "_save_checkpoint", fake_save_checkpoint)

    results = {"scoring": {"status": "pending"}}
    payload = daily_discovery.run_scoring_phase(
        date(2026, 4, 5),
        checkpoint_key="checkpoint-key",
        checkpoint={},
        results=results,
    )

    assert payload == {"topics_scored": 2}
    assert saved == [
        {
            "checkpoint_key": "checkpoint-key",
            "status": "running",
            "scoring": {
                "status": "running",
                "stage": "computing",
                "topics_processed": 25,
                "topics_total": 100,
            },
        },
        {
            "checkpoint_key": "checkpoint-key",
            "status": "running",
            "scoring": {
                "status": "running",
                "stage": "saving",
                "topics_processed": 100,
                "topics_total": 100,
                "topics_saved": 50,
            },
        },
    ]
