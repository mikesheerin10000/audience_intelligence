import unittest
from datetime import date
from unittest.mock import patch

from config.scoring_weights import BREADTH_MULTIPLIERS, SIGNAL_THRESHOLD, SOURCE_WEIGHTS


class TestScoringWeights(unittest.TestCase):
    def test_all_sources_have_weights(self):
        expected = {
            "google_trends",
            "reddit",
            "kindle",
            "tiktok",
        }
        assert set(SOURCE_WEIGHTS.keys()) == expected

    def test_youtube_weight_removed(self):
        assert "youtube" not in SOURCE_WEIGHTS

    def test_weights_positive(self):
        for source, weight in SOURCE_WEIGHTS.items():
            assert weight > 0, f"{source} weight should be positive"

    def test_breadth_multipliers_increasing(self):
        prev = 0
        for count in sorted(BREADTH_MULTIPLIERS.keys()):
            assert BREADTH_MULTIPLIERS[count] >= prev, (
                f"Breadth multiplier for {count} should be >= {prev}"
            )
            prev = BREADTH_MULTIPLIERS[count]

    def test_signal_threshold(self):
        assert SIGNAL_THRESHOLD == 25


class TestCompositeScoring(unittest.TestCase):
    @patch("engine.cross_platform.compute_all_velocities")
    @patch("engine.cross_platform.has_existing_adaptation")
    def test_single_platform(self, mock_adapt, mock_velocities):
        mock_adapt.return_value = False
        mock_velocities.return_value = {
            "google_trends": {
                "interest_over_time": 80.0,
                "_max": 80.0,
                "_avg": 80.0,
                "_count": 1,
            }
        }

        from engine.cross_platform import compute_composite_score

        result = compute_composite_score(1, date(2026, 1, 15))

        assert result["platform_count"] == 1
        assert result["composite_score"] > 0
        assert result["composite_score"] <= 100

    @patch("engine.cross_platform.compute_all_velocities")
    @patch("engine.cross_platform.has_existing_adaptation")
    def test_multi_platform_higher_score(self, mock_adapt, mock_velocities):
        mock_adapt.return_value = False
        mock_velocities.return_value = {
            "google_trends": {
                "interest_over_time": 70.0,
                "_max": 70.0,
                "_avg": 70.0,
                "_count": 1,
            },
            "reddit": {
                "subscriber_count": 50.0,
                "_max": 50.0,
                "_avg": 50.0,
                "_count": 1,
            },
            "kindle": {
                "bsr": 60.0,
                "_max": 60.0,
                "_avg": 60.0,
                "_count": 1,
            },
        }

        from engine.cross_platform import compute_composite_score

        result = compute_composite_score(1, date(2026, 1, 15))

        assert result["platform_count"] == 3
        assert result["composite_score"] > 0

    @patch("engine.cross_platform.compute_all_velocities")
    @patch("engine.cross_platform.has_existing_adaptation")
    def test_adaptation_penalty(self, mock_adapt, mock_velocities):
        mock_velocities.return_value = {
            "google_trends": {
                "interest_over_time": 70.0,
                "_max": 70.0,
                "_avg": 70.0,
                "_count": 1,
            },
        }

        mock_adapt.return_value = False
        from engine.cross_platform import compute_composite_score

        result_no_adapt = compute_composite_score(1, date(2026, 1, 15))

        mock_adapt.return_value = True
        result_with_adapt = compute_composite_score(1, date(2026, 1, 15))

        assert result_with_adapt["composite_score"] < result_no_adapt["composite_score"]


class TestScoringPersistence(unittest.TestCase):
    def test_save_scores_batches_and_reports_progress(self):
        from engine import cross_platform

        writes = []
        progress = []

        def fake_execute_write(_sql, params=None):
            writes.append(params)
            return []

        with patch.object(
            cross_platform, "execute_write", side_effect=fake_execute_write
        ):
            cross_platform.save_scores(
                [
                    {
                        "topic_id": 1,
                        "score_date": date(2026, 1, 15),
                        "google_trends_velocity": 1.0,
                        "youtube_velocity": 0.0,
                        "reddit_velocity": 0.0,
                        "kindle_velocity": 0.0,
                        "tiktok_velocity": 0.0,
                        "platform_count": 1,
                        "platform_breadth_score": 1.0,
                        "composite_score": 1.0,
                        "composite_rank": 1,
                        "score_7d_change": None,
                        "score_30d_change": None,
                    },
                    {
                        "topic_id": 2,
                        "score_date": date(2026, 1, 15),
                        "google_trends_velocity": 2.0,
                        "youtube_velocity": 0.0,
                        "reddit_velocity": 0.0,
                        "kindle_velocity": 0.0,
                        "tiktok_velocity": 0.0,
                        "platform_count": 1,
                        "platform_breadth_score": 2.0,
                        "composite_score": 2.0,
                        "composite_rank": 2,
                        "score_7d_change": None,
                        "score_30d_change": None,
                    },
                    {
                        "topic_id": 3,
                        "score_date": date(2026, 1, 15),
                        "google_trends_velocity": 3.0,
                        "youtube_velocity": 0.0,
                        "reddit_velocity": 0.0,
                        "kindle_velocity": 0.0,
                        "tiktok_velocity": 0.0,
                        "platform_count": 1,
                        "platform_breadth_score": 3.0,
                        "composite_score": 3.0,
                        "composite_rank": 3,
                        "score_7d_change": None,
                        "score_30d_change": None,
                    },
                ],
                date(2026, 1, 15),
                batch_size=2,
                progress_callback=progress.append,
            )

        assert len(writes) == 3
        assert progress == [
            {"stage": "saving", "topics_saved": 2, "topics_total": 3},
            {"stage": "saving", "topics_saved": 3, "topics_total": 3},
        ]


if __name__ == "__main__":
    unittest.main()
