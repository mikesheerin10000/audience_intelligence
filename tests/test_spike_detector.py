import unittest
from datetime import date
from unittest.mock import patch

from engine.spike_detector import (
    METRIC_SOURCE_MAP,
    _check_breakout_from_index,
    _mean,
    compute_all_velocities_for_topics,
    compute_velocity,
)


class TestMean(unittest.TestCase):
    def test_basic(self):
        assert _mean([1, 2, 3]) == 2.0

    def test_empty(self):
        assert _mean([]) == 0.0

    def test_single(self):
        assert _mean([5.0]) == 5.0


class TestComputeVelocity(unittest.TestCase):
    @patch("engine.spike_detector.get_metric_history")
    @patch("engine.spike_detector._check_breakout")
    def test_insufficient_data_bootstrap(self, mock_breakout, mock_history):
        mock_breakout.return_value = False
        mock_history.return_value = [10, 20, 30]
        result = compute_velocity(
            1, "google_trends", "interest_over_time", date(2026, 1, 15)
        )
        # <7 data points triggers bootstrap scoring (capped at 50)
        # current=30, threshold=50, ratio=0.6, score=min(50, 0.6*25)=15.0
        assert result is not None
        assert 0 < result <= 50

    @patch("engine.spike_detector.get_metric_history")
    @patch("engine.spike_detector._check_breakout")
    def test_insufficient_data_no_threshold(self, mock_breakout, mock_history):
        mock_breakout.return_value = False
        mock_history.return_value = [10, 20, 30]
        result = compute_velocity(
            1, "google_trends", "unknown_metric", date(2026, 1, 15)
        )
        assert result is None

    @patch("engine.spike_detector.get_metric_history")
    @patch("engine.spike_detector._check_breakout")
    def test_flat_trend(self, mock_breakout, mock_history):
        mock_breakout.return_value = False
        mock_history.return_value = [50.0] * 30
        result = compute_velocity(1, "reddit", "posts_per_day_avg", date(2026, 1, 15))
        assert result is not None
        assert result >= 0
        assert result <= 100

    @patch("engine.spike_detector.get_metric_history")
    @patch("engine.spike_detector._check_breakout")
    def test_spiking_trend(self, mock_breakout, mock_history):
        mock_breakout.return_value = False
        values = [10.0] * 23 + [50.0] * 7
        mock_history.return_value = values
        result = compute_velocity(1, "reddit", "subscriber_count", date(2026, 1, 15))
        assert result is not None
        assert result > 40

    @patch("engine.spike_detector.get_metric_history")
    @patch("engine.spike_detector._check_breakout")
    def test_breakout_google_trends(self, mock_breakout, mock_history):
        mock_breakout.return_value = True
        mock_history.return_value = [10.0] * 30
        result = compute_velocity(
            1, "google_trends", "interest_over_time", date(2026, 1, 15)
        )
        assert result is not None
        assert result >= 95

    @patch("engine.spike_detector.get_metric_history")
    @patch("engine.spike_detector._check_breakout")
    def test_300pct_spike_bonus(self, mock_breakout, mock_history):
        mock_breakout.return_value = False
        values = [10.0] * 23 + [40.0] * 7
        mock_history.return_value = values
        result = compute_velocity(1, "reddit", "subscriber_count", date(2026, 1, 15))
        assert result is not None
        assert result > 40

    def test_metric_source_map_excludes_youtube(self):
        assert "youtube" not in METRIC_SOURCE_MAP


class TestBatchVelocityLoading(unittest.TestCase):
    def test_check_breakout_from_index_accepts_iso_date_strings(self):
        history_index = {
            1: {
                "google_trends": {
                    "breakout_flag": [
                        {
                            "snapshot_date": "2026-01-15",
                            "metric_value": 1,
                            "metadata": {},
                        }
                    ]
                }
            }
        }

        assert (
            _check_breakout_from_index(
                history_index,
                1,
                "google_trends",
                date(2026, 1, 15),
            )
            is True
        )

    def test_compute_all_velocities_for_topics_uses_one_history_query(self):
        from engine import spike_detector

        calls = []

        def fake_execute_query(_query, params=None):
            calls.append(params)
            return [
                {
                    "topic_id": 1,
                    "source": "reddit",
                    "metric_name": "subscriber_count",
                    "metric_value": 10,
                    "metadata": {},
                    "snapshot_date": date(2026, 1, 13),
                },
                {
                    "topic_id": 1,
                    "source": "reddit",
                    "metric_name": "subscriber_count",
                    "metric_value": 20,
                    "metadata": {},
                    "snapshot_date": date(2026, 1, 14),
                },
                {
                    "topic_id": 1,
                    "source": "reddit",
                    "metric_name": "subscriber_count",
                    "metric_value": 30,
                    "metadata": {},
                    "snapshot_date": date(2026, 1, 15),
                },
                {
                    "topic_id": 2,
                    "source": "reddit",
                    "metric_name": "subscriber_count",
                    "metric_value": 8,
                    "metadata": {},
                    "snapshot_date": date(2026, 1, 13),
                },
                {
                    "topic_id": 2,
                    "source": "reddit",
                    "metric_name": "subscriber_count",
                    "metric_value": 9,
                    "metadata": {},
                    "snapshot_date": date(2026, 1, 14),
                },
                {
                    "topic_id": 2,
                    "source": "reddit",
                    "metric_name": "subscriber_count",
                    "metric_value": 10,
                    "metadata": {},
                    "snapshot_date": date(2026, 1, 15),
                },
            ]

        with patch.object(
            spike_detector, "execute_query", side_effect=fake_execute_query
        ):
            result = compute_all_velocities_for_topics([1, 2], date(2026, 1, 15))

        assert len(calls) == 1
        assert calls[0][3] == date(2026, 1, 15)
        assert calls[0][4] == date(2025, 10, 17)
        assert set(result.keys()) == {1, 2}
        assert "reddit" in result[1]
        assert "reddit" in result[2]


if __name__ == "__main__":
    unittest.main()
