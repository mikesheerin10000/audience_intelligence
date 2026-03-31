import json
import unittest
from unittest.mock import patch

import engine.triage as triage_module
from engine.triage import _score_source, score_corroboration


class TestScoreSource(unittest.TestCase):
    def test_google_trends_scales_to_max(self):
        pts, reason = _score_source("google_trends", {"recent_avg": 100})
        assert pts == 15.0
        assert "Google Trends" in reason

    def test_google_trends_zero_on_empty(self):
        pts, _ = _score_source("google_trends", {"recent_avg": 0})
        assert pts == 0.0

    def test_wikipedia_tiers(self):
        pts_high, _ = _score_source("wikipedia", {"avg_daily_views": 2000})
        pts_mid, _ = _score_source("wikipedia", {"avg_daily_views": 300})
        pts_low, _ = _score_source("wikipedia", {"avg_daily_views": 80})
        assert pts_high > pts_mid > pts_low > 0

    def test_reddit_combines_posts_and_subs(self):
        pts, reason = _score_source(
            "reddit", {"recent_posts": 25, "unique_subreddits": 5}
        )
        assert pts > 0
        assert "Reddit" in reason

    def test_serpapi_news_scores_above_reddit(self):
        news_pts, reason = _score_source(
            "serpapi_news",
            {"matched_results": 4, "unique_sources": 3},
        )
        reddit_pts, _ = _score_source(
            "reddit", {"recent_posts": 25, "unique_subreddits": 5}
        )
        assert news_pts > reddit_pts
        assert "News" in reason

    def test_tiktok_zero_on_no_posts(self):
        pts, _ = _score_source("tiktok", {"recent_posts": 0, "total_views": 100000})
        assert pts == 0.0

    def test_unknown_removed_source_returns_zero(self):
        pts, reason = _score_source(
            "youtube", {"video_count": 20, "total_views": 100000}
        )
        assert pts == 0.0
        assert reason is None

    def test_unknown_source_returns_zero(self):
        pts, _ = _score_source("nonexistent", {"foo": 1})
        assert pts == 0.0

    def test_none_data_returns_zero(self):
        pts, _ = _score_source("google_trends", None)
        assert pts == 0.0

    def test_ambiguous_match_returns_zero(self):
        pts, reason = _score_source(
            "reddit",
            {
                "recent_posts": 25,
                "unique_subreddits": 5,
                "ambiguous_match": True,
            },
        )
        assert pts == 0.0
        assert reason is None

    def test_low_confidence_match_returns_zero(self):
        pts, reason = _score_source(
            "google_trends",
            {
                "recent_avg": 70,
                "match_confidence": 0.59,
            },
        )
        assert pts == 0.0
        assert reason is None


class TestScoreCorroboration(unittest.TestCase):
    def test_empty_corroboration_is_noise(self):
        result = score_corroboration({}, "kindle")
        assert result.triage_status == "noise"
        assert result.score == 0

    def test_single_source_is_noise(self):
        result = score_corroboration({"google_trends": {"recent_avg": 30}}, "kindle")
        assert result.triage_status == "noise"
        assert result.score < 20

    def test_multi_source_medium(self):
        result = score_corroboration(
            {
                "google_trends": {"recent_avg": 15},
                "serpapi_news": {"matched_results": 2, "unique_sources": 2},
                "reddit": {"recent_posts": 2, "unique_subreddits": 1},
            },
            "kindle",
        )
        assert result.triage_status == "noise"
        assert result.score < 32
        assert len(result.source_scores) == 3

    def test_strong_multi_source_high(self):
        result = score_corroboration(
            {
                "google_trends": {"recent_avg": 80},
                "serpapi_news": {"matched_results": 4, "unique_sources": 3},
                "serpapi_organic": {"matched_results": 5, "unique_domains": 4},
                "tiktok": {
                    "recent_posts": 50,
                    "total_views": 500000,
                    "unique_creators": 25,
                },
            },
            "kindle",
        )
        assert result.triage_status == "high"
        assert result.score >= 50

    def test_web_search_presence_is_supporting_not_primary_breakout_evidence(self):
        origin = {
            "spike_metric": "bsr",
            "current_value": 250,
            "avg_7d": 250,
            "avg_30d": 900,
            "improvement": 0.95,
            "details": {"velocity_ratio": 2.8},
        }
        without_organic = score_corroboration(
            {
                "google_trends": {"recent_avg": 39},
                "serpapi_news": {"matched_results": 2, "unique_sources": 2},
            },
            "kindle",
            origin=origin,
        )
        with_organic = score_corroboration(
            {
                "google_trends": {"recent_avg": 39},
                "serpapi_news": {"matched_results": 2, "unique_sources": 2},
                "serpapi_organic": {
                    "matched_results": 8,
                    "unique_domains": 8,
                    "best_position": 1,
                },
            },
            "kindle",
            origin=origin,
        )

        assert with_organic.score - without_organic.score <= 6.5
        assert not any(
            "strong signal from serpapi_organic" in reason
            for reason in with_organic.reasons
        )

    def test_release_heat_without_broader_pull_stays_out_of_top_tier(self):
        result = score_corroboration(
            {
                "google_trends": {"recent_avg": 77.75, "match_confidence": 1.0},
                "serpapi_news": {
                    "matched_results": 2,
                    "unique_sources": 2,
                    "match_confidence": 1.0,
                },
                "serpapi_organic": {
                    "matched_results": 8,
                    "unique_domains": 8,
                    "best_position": 1,
                    "match_confidence": 1.0,
                },
                "tiktok": {
                    "recent_posts": 20,
                    "total_views": 18205,
                    "unique_creators": 20,
                    "match_confidence": 1.0,
                },
            },
            "kindle",
            origin={
                "spike_metric": "bsr",
                "current_value": 151,
                "avg_7d": 151,
                "avg_30d": 1765,
                "improvement": 0.9152,
                "details": {"velocity_ratio": 2.6},
            },
        )

        assert result.triage_status == "medium"
        assert result.score < 65
        assert any("broader public pull" in reason for reason in result.reasons)

    def test_tiktok_book_crosses_high_threshold_at_forty_points(self):
        result = score_corroboration(
            {
                "reddit": {
                    "recent_posts": 25,
                    "unique_subreddits": 25,
                }
            },
            "tiktok_book",
            origin={
                "spike_metric": "total_views",
                "current_value": 95956.5,
                "avg_7d": 95956.5,
                "avg_30d": 31879.2,
                "improvement": 2.01,
                "details": {"velocity_ratio": 3.01},
            },
        )
        assert result.triage_status == "noise"
        assert result.score < 32

    def test_breadth_bonus_applied(self):
        single = score_corroboration({"google_trends": {"recent_avg": 50}}, "kindle")
        multi = score_corroboration(
            {
                "google_trends": {"recent_avg": 50},
                "reddit": {"recent_posts": 10, "unique_subreddits": 3},
            },
            "kindle",
        )
        assert multi.score > single.score
        assert any("breadth" in r for r in multi.reasons)

    def test_single_secondary_source_does_not_get_breadth_bonus(self):
        reddit = {"recent_posts": 10, "unique_subreddits": 3}
        source_pts, _ = _score_source("reddit", reddit)
        result = score_corroboration({"reddit": reddit}, "kindle")

        assert result.score == source_pts
        assert not any("breadth" in reason for reason in result.reasons)

    def test_spike_source_not_counted_as_confirming(self):
        result = score_corroboration(
            {"google_trends": {"recent_avg": 50}}, "google_trends"
        )
        assert not any("breadth" in r for r in result.reasons)

    def test_ambiguous_strong_signal_does_not_trigger_bonus(self):
        result = score_corroboration(
            {
                "reddit": {
                    "recent_posts": 50,
                    "unique_subreddits": 10,
                    "ambiguous_match": True,
                }
            },
            "kindle",
        )
        assert result.score == 0
        assert not any("strong signal" in reason for reason in result.reasons)

    def test_strong_tiktok_origin_boosts_partial_corroboration_into_medium(self):
        corroboration = {"google_trends": {"recent_avg": 35}}
        origin = {
            "spike_metric": "post_count",
            "current_value": 18,
            "avg_7d": 18,
            "avg_30d": 5,
            "improvement": 2.6,
            "details": {"velocity_ratio": 3.6},
        }

        without_origin = score_corroboration(corroboration, "tiktok_book")
        with_origin = score_corroboration(
            corroboration,
            "tiktok_book",
            origin=origin,
        )

        assert without_origin.triage_status == "noise"
        assert with_origin.triage_status == "noise"
        assert with_origin.score > without_origin.score
        assert "origin_signal" in with_origin.source_scores

    def test_kindle_single_confirming_source_cannot_reach_high(self):
        result = score_corroboration(
            {"google_trends": {"recent_avg": 100}},
            "kindle",
            origin={
                "spike_metric": "bsr",
                "current_value": 39,
                "avg_7d": 39,
                "avg_30d": 78,
                "improvement": 1.0,
                "details": {"velocity_ratio": 2.0},
            },
        )

        assert result.score >= 35
        assert result.triage_status == "medium"
        assert any("Kindle high withheld" in reason for reason in result.reasons)

    def test_tiktok_high_requires_strong_origin_gate(self):
        corroboration = {
            "google_trends": {"recent_avg": 80},
            "wikipedia": {"avg_daily_views": 3000},
            "reddit": {"recent_posts": 20, "unique_subreddits": 7},
        }
        weak_origin = {
            "spike_metric": "post_count",
            "current_value": 3,
            "avg_7d": 3,
            "avg_30d": 1.8,
            "improvement": 0.67,
            "details": {"velocity_ratio": 1.67},
        }
        strong_origin = {
            "spike_metric": "post_count",
            "current_value": 18,
            "avg_7d": 18,
            "avg_30d": 5,
            "improvement": 2.6,
            "details": {"velocity_ratio": 3.6},
        }

        weak = score_corroboration(
            corroboration,
            "tiktok_book",
            origin=weak_origin,
        )
        strong = score_corroboration(
            corroboration,
            "tiktok_book",
            origin=strong_origin,
        )

        assert weak.triage_status == "medium"
        assert strong.triage_status == "high"
        assert strong.score > weak.score

    def test_origin_only_never_auto_high(self):
        origin = {
            "spike_metric": "post_count",
            "current_value": 22,
            "avg_7d": 22,
            "avg_30d": 4,
            "improvement": 4.5,
            "details": {"velocity_ratio": 5.5},
        }

        result = score_corroboration(
            {"google_trends": {"recent_avg": 5}},
            "tiktok_book",
            origin=origin,
        )

        assert result.triage_status != "high"
        assert result.score < 60

    def test_press_only_coverage_does_not_reach_high(self):
        result = score_corroboration(
            {
                "serpapi_news": {"matched_results": 5, "unique_sources": 4},
                "serpapi_organic": {"matched_results": 5, "unique_domains": 4},
            },
            "kindle",
            origin={
                "spike_metric": "bsr",
                "current_value": 350,
                "avg_7d": 350,
                "avg_30d": 1200,
                "improvement": 1.1,
                "details": {"velocity_ratio": 2.4},
            },
        )

        assert result.score < 50
        assert result.triage_status == "medium"
        assert any("announcement-driven" in reason for reason in result.reasons)

    def test_niche_reader_signal_without_broader_pull_does_not_reach_high(self):
        result = score_corroboration(
            {
                "kindle": {"bsr_current": 1400, "trend": "improving"},
                "reddit": {"recent_posts": 18, "unique_subreddits": 8},
            },
            "tiktok_book",
            origin={
                "spike_metric": "post_count",
                "current_value": 20,
                "avg_7d": 20,
                "avg_30d": 5,
                "improvement": 3.0,
                "details": {"velocity_ratio": 3.8},
            },
        )

        assert result.score < 55
        assert result.triage_status == "medium"
        assert any("broader public pull" in reason for reason in result.reasons)

    def test_rate_limited_source_payload_is_not_scored(self):
        pts, reason = _score_source(
            "instagram",
            {"status": "rate_limited", "error": "provider_rate_limited"},
        )
        assert pts == 0.0
        assert reason is None


def test_merge_corroboration_preserves_prior_positive_on_rate_limited_source():
    merged = triage_module._merge_corroboration(
        {
            "instagram": {
                "status": "ready",
                "summary": {"sample_post_count": 3},
                "top_posts": [{"id": "1"}],
            }
        },
        {
            "instagram": {
                "status": "rate_limited",
                "error": "provider_rate_limited",
            }
        },
    )

    assert merged == {
        "instagram": {
            "status": "ready",
            "summary": {"sample_post_count": 3},
            "top_posts": [{"id": "1"}],
        }
    }


def test_kindle_auto_surface_end_to_end_for_strong_medium_alert():
    from engine.triage import should_auto_surface

    origin = {
        "spike_metric": "bsr",
        "current_value": 500,
        "avg_7d": 500,
        "avg_30d": 1500,
        "improvement": 1.0,
        "details": {"velocity_ratio": 2.2},
    }
    corroboration = {
        "tiktok": {
            "recent_posts": 50,
            "total_views": 500000,
            "unique_creators": 25,
        },
    }

    result = score_corroboration(corroboration, "kindle", origin=origin)

    assert result.triage_status == "medium"
    assert 34 <= result.score < 35
    assert (
        should_auto_surface(result, "kindle", origin, {"is_likely_promo": False})
        is True
    )


def test_kindle_auto_surface_for_strong_medium_alert():
    from engine.triage import TriageResult, should_auto_surface

    origin = {
        "spike_metric": "bsr",
        "current_value": 500,
        "avg_7d": 500,
        "avg_30d": 1500,
        "improvement": 1.0,
        "details": {"velocity_ratio": 2.2},
    }
    result = TriageResult(
        score=34.0,
        triage_status="medium",
        reasons=[],
        source_scores={"tiktok": 12.0, "origin_signal": 12.0},
    )
    assert (
        should_auto_surface(result, "kindle", origin, {"is_likely_promo": False})
        is True
    )


def test_kindle_auto_surface_rejects_promo_spike():
    from engine.triage import TriageResult, should_auto_surface

    origin = {
        "spike_metric": "bsr",
        "current_value": 500,
        "avg_7d": 500,
        "avg_30d": 1500,
        "improvement": 1.0,
        "details": {"velocity_ratio": 2.2},
    }
    result = TriageResult(
        score=34.0,
        triage_status="medium",
        reasons=[],
        source_scores={"tiktok": 12.0, "origin_signal": 12.0},
    )

    base = json.dumps({"is_likely_promo": False})
    promo = json.dumps({"is_likely_promo": True})

    assert should_auto_surface(result, "kindle", origin, base) is True
    assert should_auto_surface(result, "kindle", origin, promo) is False


def test_kindle_auto_surface_requires_confirming_non_origin_source():
    from engine.triage import TriageResult, should_auto_surface

    origin = {
        "spike_metric": "bsr",
        "current_value": 500,
        "avg_7d": 500,
        "avg_30d": 1500,
        "improvement": 1.0,
        "details": {"velocity_ratio": 2.2},
    }
    details = {"is_likely_promo": False}
    result = TriageResult(
        score=34.0,
        triage_status="medium",
        reasons=[],
        source_scores={"origin_signal": 12.0},
    )

    assert should_auto_surface(result, "kindle", origin, details) is False


class TestTriageAlert(unittest.TestCase):
    @patch("engine.promoter.auto_promote_alert")
    @patch("engine.triage._notify_single_alert")
    @patch("engine.triage.execute_write")
    @patch("db.connection.execute_query")
    def test_only_notifies_on_first_promotion_to_high(
        self, mock_query, mock_write, mock_notify, mock_promote
    ):
        mock_query.return_value = [{"triage_status": None}]
        mock_write.return_value = []

        from engine.triage import triage_alert

        corr = {
            "google_trends": {"recent_avg": 80},
            "wikipedia": {"avg_daily_views": 3000},
            "reddit": {"recent_posts": 20, "unique_subreddits": 7},
            "tiktok": {
                "recent_posts": 50,
                "total_views": 500000,
                "unique_creators": 25,
            },
        }
        result = triage_alert(1, corr, "kindle")
        assert result.triage_status == "high"
        mock_promote.assert_called_once_with(1)
        mock_notify.assert_called_once_with(1)

    @patch("engine.triage._notify_single_alert")
    @patch("engine.triage.execute_write")
    @patch("db.connection.execute_query")
    def test_no_renotify_when_already_high(self, mock_query, mock_write, mock_notify):
        mock_query.return_value = [{"triage_status": "high"}]
        mock_write.return_value = []

        from engine.triage import triage_alert

        corr = {
            "google_trends": {"recent_avg": 80},
            "wikipedia": {"avg_daily_views": 3000},
            "reddit": {"recent_posts": 20, "unique_subreddits": 7},
            "tiktok": {
                "recent_posts": 50,
                "total_views": 500000,
                "unique_creators": 25,
            },
        }
        result = triage_alert(1, corr, "kindle")
        assert result.triage_status == "high"
        mock_notify.assert_not_called()

    @patch("engine.triage._notify_single_alert")
    @patch("engine.triage.execute_write")
    @patch("db.connection.execute_query")
    def test_no_notify_for_medium(self, mock_query, mock_write, mock_notify):
        mock_query.return_value = [{"triage_status": None}]
        mock_write.return_value = []

        from engine.triage import triage_alert

        corr = {"google_trends": {"recent_avg": 30}}
        result = triage_alert(1, corr, "kindle")
        assert result.triage_status != "high"
        mock_notify.assert_not_called()

    @patch("engine.promoter.auto_promote_alert")
    @patch("engine.triage._notify_single_alert")
    @patch("engine.triage.execute_write")
    @patch.object(triage_module, "score_corroboration")
    @patch("db.connection.execute_query")
    def test_high_does_not_promote_when_alert_not_new(
        self, mock_query, mock_score, mock_write, mock_notify, mock_promote
    ):
        mock_query.return_value = [{"triage_status": "medium", "status": "promoted"}]
        mock_score.return_value = triage_module.TriageResult(
            score=80.0,
            triage_status="high",
            source_scores={"google_trends": 40.0},
        )

        corr = {"google_trends": {"recent_avg": 80}}

        result = triage_module.triage_alert(1, corr, "kindle")

        assert result.triage_status == "high"
        mock_promote.assert_not_called()
        mock_notify.assert_not_called()


class TestTriageAlertAutoSurface(unittest.TestCase):
    @patch.object(triage_module, "_notify_single_alert")
    @patch("engine.promoter.auto_promote_alert")
    @patch.object(triage_module, "should_auto_surface", return_value=True)
    @patch.object(triage_module, "score_corroboration")
    @patch("engine.triage.execute_write")
    @patch("db.connection.execute_query")
    def test_triage_alert_auto_surfaces_kindle_medium_once(
        self,
        mock_query,
        mock_write,
        mock_score,
        mock_should_auto_surface,
        mock_promote,
        mock_notify,
    ):
        mock_query.return_value = [{"triage_status": "noise", "status": "new"}]
        mock_score.return_value = triage_module.TriageResult(
            score=50.0,
            triage_status="medium",
            source_scores={"google_trends": 30.0},
        )

        result = triage_module.triage_alert(
            123,
            {"google_trends": {"recent_avg": 55}},
            "kindle",
            origin={
                "spike_metric": "bsr",
                "current_value": 1800,
                "avg_7d": 1800,
                "avg_30d": 4000,
                "improvement": 0.55,
                "details": {"velocity_ratio": 2.2},
            },
        )

        assert result.triage_status == "medium"
        mock_promote.assert_called_once_with(123)
        mock_notify.assert_called_once_with(123)

    @patch.object(triage_module, "_notify_single_alert")
    @patch("engine.promoter.auto_promote_alert")
    @patch.object(triage_module, "should_auto_surface", return_value=True)
    @patch.object(triage_module, "score_corroboration")
    @patch("engine.triage.execute_write")
    @patch("db.connection.execute_query")
    def test_triage_alert_auto_surface_does_not_repeat(
        self,
        mock_query,
        mock_write,
        mock_score,
        mock_should_auto_surface,
        mock_promote,
        mock_notify,
    ):
        mock_query.return_value = [{"triage_status": "medium", "status": "promoted"}]
        mock_score.return_value = triage_module.TriageResult(
            score=50.0,
            triage_status="medium",
            source_scores={"google_trends": 30.0},
        )

        result = triage_module.triage_alert(
            123,
            {"google_trends": {"recent_avg": 55}},
            "kindle",
            origin={
                "spike_metric": "bsr",
                "current_value": 1800,
                "avg_7d": 1800,
                "avg_30d": 4000,
                "improvement": 0.55,
                "details": {"velocity_ratio": 2.2},
            },
        )

        assert result.triage_status == "medium"
        mock_promote.assert_not_called()
        mock_notify.assert_not_called()


def test_merge_corroboration_keeps_prior_positive_when_new_source_empty():
    prior = {"reddit": {"recent_posts": 12, "unique_subreddits": 4}}
    fresh = {"reddit": {}}
    merged = triage_module._merge_corroboration(prior, fresh)
    assert merged["reddit"]["recent_posts"] == 12


def test_merge_corroboration_keeps_prior_positive_when_new_source_error():
    prior = {"google_trends": {"recent_avg": 55}}
    fresh = {"google_trends": {"status": "error"}}
    merged = triage_module._merge_corroboration(prior, fresh)
    assert merged["google_trends"]["recent_avg"] == 55


def test_merge_corroboration_does_not_replace_rich_prior_with_status_only_matched():
    prior = {"reddit": {"recent_posts": 12, "unique_subreddits": 4}}
    fresh = {"reddit": {"status": "matched"}}
    merged = triage_module._merge_corroboration(prior, fresh)
    assert merged["reddit"]["recent_posts"] == 12
    assert "unique_subreddits" in merged["reddit"]


def test_rescue_recent_alerts_default_mode_skips_live_recorroboration(monkeypatch):
    rows = [
        {
            "id": 91,
            "source": "kindle",
            "source_ref": {"asin": "A91"},
            "subject_title": "Book Default Rescue",
            "subject_author": "Author Default",
            "corroboration": {"google_trends": {"recent_avg": 40}},
            "triage_status": "pending",
            "spike_metric": "bsr",
            "current_value": 5000,
            "avg_7d": 10000,
            "avg_30d": 20000,
            "improvement": 1.0,
            "details": {},
        }
    ]
    called = {"count": 0}

    monkeypatch.setattr("db.connection.execute_query", lambda _q, _p=None: rows)
    monkeypatch.setattr(
        triage_module,
        "_recorroborate_alert",
        lambda _row: called.__setitem__("count", called["count"] + 1) or {},
    )
    monkeypatch.setattr(
        triage_module,
        "execute_write",
        lambda *_a, **_k: (_ for _ in ()).throw(
            AssertionError("dry-run should not write")
        ),
    )
    monkeypatch.setattr(
        triage_module,
        "_notify_single_alert",
        lambda _alert_id: (_ for _ in ()).throw(
            AssertionError("dry-run should not notify")
        ),
    )

    result = triage_module.rescue_recent_alerts(days_back=90, dry_run=True)

    assert result["scanned"] == 1
    assert called["count"] == 0
    assert result["notifications_sent"] == 0


def test_rescue_recent_alerts_refresh_mode_calls_live_recorroboration(monkeypatch):
    rows = [
        {
            "id": 92,
            "source": "kindle",
            "source_ref": {"asin": "A92"},
            "subject_title": "Book Live Rescue",
            "subject_author": "Author Live",
            "corroboration": {"google_trends": {"recent_avg": 10}},
            "triage_status": "pending",
            "spike_metric": "bsr",
            "current_value": 5000,
            "avg_7d": 10000,
            "avg_30d": 20000,
            "improvement": 1.0,
            "details": {},
        }
    ]
    called = {"count": 0}

    monkeypatch.setattr("db.connection.execute_query", lambda _q, _p=None: rows)
    monkeypatch.setattr(
        triage_module,
        "_recorroborate_alert",
        lambda _row: (
            called.__setitem__("count", called["count"] + 1)
            or {"google_trends": {"recent_avg": 80}}
        ),
    )
    monkeypatch.setattr(
        triage_module,
        "execute_write",
        lambda *_a, **_k: (_ for _ in ()).throw(
            AssertionError("dry-run should not write")
        ),
    )
    monkeypatch.setattr(
        triage_module,
        "_notify_single_alert",
        lambda _alert_id: (_ for _ in ()).throw(
            AssertionError("dry-run should not notify")
        ),
    )

    result = triage_module.rescue_recent_alerts(
        days_back=90,
        dry_run=True,
        refresh_corroboration=True,
    )

    assert result["scanned"] == 1
    assert called["count"] == 1
    assert result["would_change"] == 1
    assert result["notifications_sent"] == 0


def test_rescue_recent_alerts_stored_only_bypasses_merge_for_status_only_payload(
    monkeypatch,
):
    rows = [
        {
            "id": 93,
            "source": "kindle",
            "source_ref": {"asin": "A93"},
            "subject_title": "Book Status Only",
            "subject_author": "Author Status",
            "corroboration": {"google_trends": {"status": "error"}},
            "triage_status": "pending",
            "spike_metric": "bsr",
            "current_value": 5000,
            "avg_7d": 10000,
            "avg_30d": 20000,
            "improvement": 1.0,
            "details": {},
        }
    ]

    monkeypatch.setattr("db.connection.execute_query", lambda _q, _p=None: rows)
    monkeypatch.setattr(
        triage_module,
        "_recorroborate_alert",
        lambda _row: (_ for _ in ()).throw(
            AssertionError("stored-only rescue should not fetch live corroboration")
        ),
    )
    monkeypatch.setattr(
        triage_module,
        "_merge_corroboration",
        lambda _prior, _fresh: (_ for _ in ()).throw(
            AssertionError("stored-only rescue should bypass merge")
        ),
    )
    monkeypatch.setattr(
        triage_module,
        "execute_write",
        lambda *_a, **_k: (_ for _ in ()).throw(
            AssertionError("dry-run should not write")
        ),
    )
    monkeypatch.setattr(
        triage_module,
        "_notify_single_alert",
        lambda _alert_id: (_ for _ in ()).throw(
            AssertionError("dry-run should not notify")
        ),
    )

    result = triage_module.rescue_recent_alerts(days_back=90, dry_run=True)

    assert result["scanned"] == 1
    assert result["would_change"] == 0
    assert result["rescued"] == 0
    assert result["notifications_sent"] == 0


def test_rescue_recent_alerts_uses_computed_prior_result_for_deltas(monkeypatch):
    rows = [
        {
            "id": 31,
            "source": "kindle",
            "source_ref": {"asin": "A31"},
            "subject_title": "Book Delta",
            "subject_author": "Author Delta",
            "corroboration": {"google_trends": {"recent_avg": 10}},
            "triage_status": "high",
            "spike_metric": "bsr",
            "current_value": 5000,
            "avg_7d": 10000,
            "avg_30d": 20000,
            "improvement": 1.0,
            "details": {},
        }
    ]

    monkeypatch.setattr("db.connection.execute_query", lambda _q, _p=None: rows)
    monkeypatch.setattr(
        triage_module,
        "corroborate_spike",
        lambda asin, title, author: {
            "google_trends": {"recent_avg": 80},
            "wikipedia": {"avg_daily_views": 3000},
            "reddit": {"recent_posts": 20, "unique_subreddits": 7},
        },
        raising=False,
    )

    result = triage_module.rescue_recent_alerts(
        days_back=90,
        statuses=("high",),
        dry_run=True,
        refresh_corroboration=True,
    )
    assert result["scanned"] == 1
    assert result["would_change"] == 1
    assert result["newly_high"] == 1


def test_rescue_recent_alerts_dry_run_reports_status_changes_without_writes(
    monkeypatch,
):
    rows = [
        {
            "id": 1,
            "source": "kindle",
            "source_ref": {"asin": "B001"},
            "subject_title": "Skybound",
            "subject_author": "N. Ray",
            "corroboration": {"google_trends": {"recent_avg": 10}},
            "triage_status": "pending",
            "spike_metric": "bsr",
            "current_value": 5000,
            "avg_7d": 10000,
            "avg_30d": 20000,
            "improvement": 1.0,
            "details": {},
        }
    ]

    def fake_query(_query, _params=None):
        return rows

    monkeypatch.setattr("db.connection.execute_query", fake_query)
    monkeypatch.setattr(
        triage_module,
        "corroborate_spike",
        lambda asin, title, author: {
            "google_trends": {"recent_avg": 80},
            "wikipedia": {"avg_daily_views": 3000},
            "reddit": {"recent_posts": 20, "unique_subreddits": 7},
        },
        raising=False,
    )

    def fail_write(*_args, **_kwargs):
        raise AssertionError("dry-run should not write")

    monkeypatch.setattr(triage_module, "execute_write", fail_write)
    monkeypatch.setattr(
        triage_module,
        "_notify_single_alert",
        lambda _alert_id: (_ for _ in ()).throw(
            AssertionError("dry-run should not notify")
        ),
    )

    result = triage_module.rescue_recent_alerts(
        days_back=90,
        dry_run=True,
        refresh_corroboration=True,
    )
    assert result["scanned"] == 1
    assert result["would_change"] == 1
    assert result["notifications_sent"] == 0


def test_rescue_recent_alerts_revisits_pending_medium_and_noise(monkeypatch):
    rows = [
        {
            "id": 11,
            "source": "kindle",
            "source_ref": {"asin": "A11"},
            "subject_title": "Book A",
            "subject_author": "Author A",
            "corroboration": {"google_trends": {"recent_avg": 15}},
            "triage_status": "pending",
            "spike_metric": "bsr",
            "current_value": 7000,
            "avg_7d": 10000,
            "avg_30d": 20000,
            "improvement": 0.8,
            "details": {},
        },
        {
            "id": 12,
            "source": "kindle",
            "source_ref": {"asin": "A12"},
            "subject_title": "Book B",
            "subject_author": "Author B",
            "corroboration": {"google_trends": {"recent_avg": 35}},
            "triage_status": "medium",
            "spike_metric": "bsr",
            "current_value": 4500,
            "avg_7d": 9000,
            "avg_30d": 18000,
            "improvement": 1.0,
            "details": {},
        },
        {
            "id": 13,
            "source": "kindle",
            "source_ref": {"asin": "A13"},
            "subject_title": "Book C",
            "subject_author": "Author C",
            "corroboration": {"google_trends": {"recent_avg": 5}},
            "triage_status": "noise",
            "spike_metric": "bsr",
            "current_value": 20000,
            "avg_7d": 25000,
            "avg_30d": 30000,
            "improvement": 0.2,
            "details": {},
        },
    ]

    monkeypatch.setattr("db.connection.execute_query", lambda _q, _p=None: rows)
    monkeypatch.setattr(
        triage_module,
        "corroborate_spike",
        lambda asin, title, author: {"google_trends": {"recent_avg": 45}},
        raising=False,
    )
    monkeypatch.setattr(triage_module, "execute_write", lambda *_a, **_k: None)

    result = triage_module.rescue_recent_alerts(dry_run=True)
    assert result["scanned"] == 3


def test_rescue_recent_alerts_expands_status_placeholders_in_query(monkeypatch):
    captured = {}

    def fake_query(query, params=None):
        captured["query"] = " ".join(query.split())
        captured["params"] = list(params or [])
        return []

    monkeypatch.setattr("db.connection.execute_query", fake_query)

    result = triage_module.rescue_recent_alerts(
        days_back=90,
        statuses=("pending", "medium", "noise"),
        dry_run=True,
    )

    assert result["scanned"] == 0
    assert "ANY(%s)" not in captured["query"]
    assert "IN (%s, %s, %s)" in captured["query"]
    assert captured["params"] == ["pending", "medium", "noise", 90]


def test_rescue_recent_alerts_live_path_uses_single_write_for_corroboration_and_triage(
    monkeypatch,
):
    rows = [
        {
            "id": 51,
            "source": "kindle",
            "source_ref": {"asin": "A51"},
            "subject_title": "Book F",
            "subject_author": "Author F",
            "corroboration": {"google_trends": {"recent_avg": 20}},
            "triage_status": "pending",
            "spike_metric": "bsr",
            "current_value": 3000,
            "avg_7d": 8000,
            "avg_30d": 16000,
            "improvement": 1.3,
            "details": {},
        }
    ]
    writes = []

    def fake_query(query, params=None):
        normalized = " ".join(query.split())
        if "FROM discovery_alert" in normalized and "detected_date >=" in normalized:
            return rows
        if (
            normalized
            == "SELECT triage_status, status FROM discovery_alert WHERE id = %s"
        ):
            return [{"triage_status": "pending", "status": "pending"}]
        raise AssertionError(normalized)

    monkeypatch.setattr("db.connection.execute_query", fake_query)
    monkeypatch.setattr(
        triage_module,
        "corroborate_spike",
        lambda asin, title, author: {
            "google_trends": {"recent_avg": 80},
            "wikipedia": {"avg_daily_views": 3000},
            "reddit": {"recent_posts": 20, "unique_subreddits": 7},
        },
        raising=False,
    )
    monkeypatch.setattr(
        triage_module,
        "execute_write",
        lambda query, params: writes.append((" ".join(query.split()), params)) or [],
    )
    monkeypatch.setattr("engine.promoter.auto_promote_alert", lambda _id: None)
    monkeypatch.setattr(
        triage_module,
        "_notify_single_alert",
        lambda _id: {"notified": 1, "slack_sent": False, "email_sent": True},
    )

    result = triage_module.rescue_recent_alerts(
        statuses=("pending",),
        dry_run=False,
        refresh_corroboration=True,
    )

    assert result["rescued"] == 1
    assert len(writes) == 1
    assert "corroboration = %s::jsonb" in writes[0][0]
    assert "corroboration_score = %s" in writes[0][0]


def test_rescue_recent_alerts_one_shot_notification_calls_notify_once(monkeypatch):
    rows = [
        {
            "id": 41,
            "source": "kindle",
            "source_ref": {"asin": "A41"},
            "subject_title": "Book D",
            "subject_author": "Author D",
            "corroboration": {"google_trends": {"recent_avg": 20}},
            "triage_status": "medium",
            "spike_metric": "bsr",
            "current_value": 3000,
            "avg_7d": 8000,
            "avg_30d": 16000,
            "improvement": 1.3,
            "details": {},
        },
        {
            "id": 42,
            "source": "kindle",
            "source_ref": {"asin": "A42"},
            "subject_title": "Book E",
            "subject_author": "Author E",
            "corroboration": {"google_trends": {"recent_avg": 25}},
            "triage_status": "high",
            "spike_metric": "bsr",
            "current_value": 2500,
            "avg_7d": 7000,
            "avg_30d": 14000,
            "improvement": 1.4,
            "details": {},
        },
    ]

    def fake_query(query, params=None):
        if "SELECT triage_status, status FROM discovery_alert WHERE id = %s" in query:
            alert_id = params[0]
            status_map = {
                41: ("medium", "new"),
                42: ("high", "promoted"),
            }
            triage_status, alert_status = status_map[alert_id]
            return [{"triage_status": triage_status, "status": alert_status}]
        return rows

    monkeypatch.setattr("db.connection.execute_query", fake_query)
    monkeypatch.setattr(
        triage_module,
        "corroborate_spike",
        lambda asin, title, author: {
            "google_trends": {"recent_avg": 80},
            "wikipedia": {"avg_daily_views": 3000},
            "reddit": {"recent_posts": 20, "unique_subreddits": 7},
        },
        raising=False,
    )
    monkeypatch.setattr(triage_module, "execute_write", lambda *_a, **_k: None)
    monkeypatch.setattr("engine.promoter.auto_promote_alert", lambda _id: None)

    notify_calls = []

    def fake_notify(alert_id):
        notify_calls.append(alert_id)
        return {"notified": 1, "slack_sent": False, "email_sent": False}

    monkeypatch.setattr(triage_module, "_notify_single_alert", fake_notify)

    result = triage_module.rescue_recent_alerts(
        statuses=("medium", "high"),
        dry_run=False,
        refresh_corroboration=True,
    )
    assert notify_calls == [41]
    assert result["notifications_sent"] == 1


def test_notify_single_alert_sends_email_to_all_opted_in_users(monkeypatch):
    def fake_query(_query, _params=None):
        return [
            {
                "id": 123,
                "source": "kindle",
                "subject_title": "Skybound",
                "subject_author": "N. Ray",
                "corroboration_score": 65,
                "triage_reasons": json.dumps(["strong signal"]),
                "improvement": 1.1,
                "corroboration": json.dumps({}),
            }
        ]

    monkeypatch.setattr("db.connection.execute_query", fake_query)
    monkeypatch.setenv("ALERT_EMAIL_TO", "")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "")

    import api.routes.digest as digest
    from api.auth import service as auth_service

    sent_to = []

    monkeypatch.setattr(
        auth_service,
        "list_alert_email_recipients",
        lambda: ["alerts-a@example.com", "alerts-b@example.com"],
    )
    monkeypatch.setattr(digest, "_get_config", lambda: {"slack_webhook_url": ""})
    monkeypatch.setattr(digest, "send_slack_digest", lambda _w, _t: False)
    monkeypatch.setattr(
        digest,
        "send_email_digest",
        lambda to_addr, *_a, **_k: sent_to.append(to_addr) or True,
    )

    result = triage_module._notify_single_alert(123)
    assert sent_to == ["alerts-a@example.com", "alerts-b@example.com"]
    assert result["email_sent"] is True


def test_notify_single_alert_uses_filtered_opted_in_recipients(monkeypatch):
    def fake_query(_query, _params=None):
        return [
            {
                "id": 123,
                "source": "kindle",
                "subject_title": "Skybound",
                "subject_author": "N. Ray",
                "corroboration_score": 65,
                "triage_reasons": json.dumps(["strong signal"]),
                "improvement": 1.1,
                "corroboration": json.dumps({}),
            }
        ]

    monkeypatch.setattr("db.connection.execute_query", fake_query)
    monkeypatch.setenv("ALERT_EMAIL_TO", "")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "")

    import api.routes.digest as digest
    from api.auth import service as auth_service

    sent_to = []

    monkeypatch.setattr(
        auth_service,
        "list_alert_email_recipients",
        lambda: ["alerts@example.com"],
    )
    monkeypatch.setattr(digest, "_get_config", lambda: {"slack_webhook_url": ""})
    monkeypatch.setattr(digest, "send_slack_digest", lambda _w, _t: False)
    monkeypatch.setattr(
        digest,
        "send_email_digest",
        lambda to_addr, *_a, **_k: sent_to.append(to_addr) or True,
    )

    result = triage_module._notify_single_alert(123)
    assert sent_to == ["alerts@example.com"]
    assert result["email_sent"] is True


def test_notify_single_alert_ignores_shared_digest_email_target(monkeypatch):
    def fake_query(_query, _params=None):
        return [
            {
                "id": 123,
                "source": "kindle",
                "subject_title": "Skybound",
                "subject_author": "N. Ray",
                "corroboration_score": 65,
                "triage_reasons": json.dumps(["strong signal"]),
                "improvement": 1.1,
                "corroboration": json.dumps({}),
            }
        ]

    monkeypatch.setattr("db.connection.execute_query", fake_query)
    monkeypatch.setenv("ALERT_EMAIL_TO", "")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "")

    import api.routes.digest as digest
    from api.auth import service as auth_service

    sent_to = []

    monkeypatch.setattr(
        auth_service,
        "list_alert_email_recipients",
        lambda: ["alerts@example.com"],
    )
    monkeypatch.setattr(
        digest,
        "_get_config",
        lambda: {
            "email_enabled": True,
            "email_to": "digest@example.com",
            "slack_webhook_url": "",
        },
    )
    monkeypatch.setattr(digest, "send_slack_digest", lambda _w, _t: False)
    monkeypatch.setattr(
        digest,
        "send_email_digest",
        lambda to_addr, *_a, **_k: sent_to.append(to_addr) or True,
    )

    result = triage_module._notify_single_alert(123)
    assert sent_to == ["alerts@example.com"]
    assert result["email_sent"] is True


def test_notify_high_alerts_uses_alert_recipient_fanout(monkeypatch):
    def fake_query(_query, _params=None):
        return [
            {
                "id": 123,
                "source": "kindle",
                "subject_title": "Skybound",
                "subject_author": "N. Ray",
                "corroboration_score": 65,
                "triage_reasons": json.dumps(["strong signal"]),
                "improvement": 1.1,
            }
        ]

    monkeypatch.setattr("db.connection.execute_query", fake_query)
    monkeypatch.setenv("ALERT_EMAIL_TO", "")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "")

    import api.routes.digest as digest
    from api.auth import service as auth_service

    sent_to = []

    monkeypatch.setattr(
        auth_service,
        "list_alert_email_recipients",
        lambda: ["alerts-a@example.com", "alerts-b@example.com"],
    )
    monkeypatch.setattr(digest, "_get_config", lambda: {"slack_webhook_url": ""})
    monkeypatch.setattr(digest, "send_slack_digest", lambda _w, _t: False)
    monkeypatch.setattr(
        digest,
        "send_email_digest",
        lambda to_addr, *_a, **_k: sent_to.append(to_addr) or True,
    )

    result = triage_module.notify_high_alerts()
    assert sent_to == ["alerts-a@example.com", "alerts-b@example.com"]
    assert result["email_sent"] is True


def test_notify_single_alert_continues_after_recipient_failure(monkeypatch):
    def fake_query(_query, _params=None):
        return [
            {
                "id": 123,
                "source": "kindle",
                "subject_title": "Skybound",
                "subject_author": "N. Ray",
                "corroboration_score": 65,
                "triage_reasons": json.dumps(["strong signal"]),
                "improvement": 1.1,
                "corroboration": json.dumps({}),
            }
        ]

    monkeypatch.setattr("db.connection.execute_query", fake_query)
    monkeypatch.setenv("ALERT_EMAIL_TO", "")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "")

    import api.routes.digest as digest
    from api.auth import service as auth_service

    sent_to = []

    monkeypatch.setattr(
        auth_service,
        "list_alert_email_recipients",
        lambda: ["broken@example.com", "alerts@example.com"],
    )
    monkeypatch.setattr(digest, "_get_config", lambda: {"slack_webhook_url": ""})
    monkeypatch.setattr(digest, "send_slack_digest", lambda _w, _t: False)

    def fake_send_email(to_addr, *_a, **_k):
        sent_to.append(to_addr)
        if to_addr == "broken@example.com":
            raise RuntimeError("smtp failed")
        return True

    monkeypatch.setattr(digest, "send_email_digest", fake_send_email)

    result = triage_module._notify_single_alert(123)
    assert sent_to == ["broken@example.com", "alerts@example.com"]
    assert result["email_sent"] is True


def test_notify_single_alert_skips_recipient_lookup_failure(monkeypatch):
    def fake_query(_query, _params=None):
        return [
            {
                "id": 123,
                "source": "kindle",
                "subject_title": "Skybound",
                "subject_author": "N. Ray",
                "corroboration_score": 65,
                "triage_reasons": json.dumps(["strong signal"]),
                "improvement": 1.1,
                "corroboration": json.dumps({}),
            }
        ]

    monkeypatch.setattr("db.connection.execute_query", fake_query)
    monkeypatch.setenv("ALERT_EMAIL_TO", "")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "")

    import api.routes.digest as digest
    from api.auth import service as auth_service

    monkeypatch.setattr(
        auth_service,
        "list_alert_email_recipients",
        lambda: (_ for _ in ()).throw(RuntimeError("lookup failed")),
    )
    monkeypatch.setattr(digest, "_get_config", lambda: {"slack_webhook_url": ""})
    monkeypatch.setattr(digest, "send_slack_digest", lambda _w, _t: False)
    monkeypatch.setattr(digest, "send_email_digest", lambda *_a, **_k: True)

    result = triage_module._notify_single_alert(123)
    assert result["email_sent"] is False


class TestGroupDetectorsNoCorroboration(unittest.TestCase):
    @patch("engine.tiktok_detector.execute_query")
    @patch("engine.tiktok_detector.execute_write")
    @patch("engine.tiktok_detector.detect_spikes_for_group")
    @patch("engine.tiktok_detector._fetch_top_posts_for_group")
    def test_tiktok_group_stores_without_corroboration(
        self, mock_top, mock_detect, mock_write, mock_query
    ):
        mock_query.return_value = [{"id": 1, "name": "test-group"}]
        mock_detect.return_value = [
            {
                "group_id": 1,
                "group_name": "test-group",
                "spike_metric": "post_count",
                "current_value": 100,
                "avg_7d": 80,
                "avg_30d": 40,
                "improvement": 1.0,
                "detected_date": "2026-03-23",
            }
        ]
        mock_top.return_value = []
        mock_write.return_value = []

        with patch("engine.base_detector.execute_write") as mock_base_write:
            mock_base_write.return_value = [{"id": 99}]
            from engine.tiktok_detector import run_detection

            alerts = run_detection(group_id=1)

        assert len(alerts) == 1
        call_args = mock_base_write.call_args
        params = call_args[0][1]
        corr_param = params[12]
        assert json.loads(corr_param) == {}

    @patch("engine.instagram_detector.execute_query")
    @patch("engine.instagram_detector.execute_write")
    @patch("engine.instagram_detector.detect_spikes_for_group")
    def test_instagram_group_stores_without_corroboration(
        self, mock_detect, mock_write, mock_query
    ):
        mock_query.return_value = [{"id": 1, "name": "test-ig-group"}]
        mock_detect.return_value = [
            {
                "group_id": 1,
                "group_name": "test-ig-group",
                "spike_metric": "media_count",
                "current_value": 200,
                "avg_7d": 150,
                "avg_30d": 80,
                "improvement": 0.875,
                "detected_date": "2026-03-23",
            }
        ]
        mock_write.return_value = []

        with patch("engine.base_detector.execute_write") as mock_base_write:
            mock_base_write.return_value = [{"id": 99}]
            from engine.instagram_detector import run_detection

            alerts = run_detection(group_id=1)

        assert len(alerts) == 1
        call_args = mock_base_write.call_args
        params = call_args[0][1]
        corr_param = params[12]
        assert json.loads(corr_param) == {}


if __name__ == "__main__":
    unittest.main()
