from datetime import datetime, timezone

from jobs import nightly_monitor


def test_check_freshness_reports_healthy_when_all_jobs_fresh(monkeypatch):
    payloads = {
        "nightly_job_success:kindle": {
            "job": "kindle",
            "last_success_at": "2026-04-27T08:00:00Z",
            "target_date": "2026-04-27",
            "result": {"rows_written": 10, "alerts_detected": 2},
        },
        "nightly_job_success:tiktok": {
            "job": "tiktok",
            "last_success_at": "2026-04-27T08:10:00Z",
            "target_date": "2026-04-27",
            "result": {"rows_written": 8, "book_alerts_detected": 1},
        },
        "nightly_job_success:refresh": {
            "job": "refresh",
            "last_success_at": "2026-04-27T10:30:00Z",
            "target_date": "2026-04-27",
            "result": {"final_status": "complete"},
        },
    }
    monkeypatch.setattr(
        nightly_monitor,
        "get_json_config",
        lambda key: payloads.get(key),
    )

    result = nightly_monitor.check_nightly_freshness(
        now=datetime(2026, 4, 28, 8, 0, tzinfo=timezone.utc),
        max_age_hours=26,
    )

    assert result["status"] == "ok"
    assert result["alerts"] == []
    assert result["jobs"]["kindle"]["age_hours"] == 24.0


def test_check_freshness_alerts_when_detector_marker_is_stale(monkeypatch):
    payloads = {
        "nightly_job_success:kindle": {
            "job": "kindle",
            "last_success_at": "2026-04-26T06:00:00Z",
            "target_date": "2026-04-26",
            "result": {"rows_written": 12, "alerts_detected": 0},
        },
        "nightly_job_success:tiktok": {
            "job": "tiktok",
            "last_success_at": "2026-04-27T08:10:00Z",
            "target_date": "2026-04-27",
            "result": {"rows_written": 8, "book_alerts_detected": 1},
        },
        "nightly_job_success:refresh": {
            "job": "refresh",
            "last_success_at": "2026-04-27T10:30:00Z",
            "target_date": "2026-04-27",
            "result": {"final_status": "complete"},
        },
    }
    monkeypatch.setattr(
        nightly_monitor,
        "get_json_config",
        lambda key: payloads.get(key),
    )

    result = nightly_monitor.check_nightly_freshness(
        now=datetime(2026, 4, 28, 9, 0, tzinfo=timezone.utc),
        max_age_hours=26,
    )

    assert result["status"] == "alert"
    assert result["alerts"] == [
        {
            "job": "kindle",
            "severity": "high",
            "reason": "stale_success_marker",
            "message": "kindle last succeeded 51.0h ago, over the 26h limit",
        }
    ]


def test_main_exits_nonzero_and_posts_alert_when_unhealthy(monkeypatch):
    sent = []
    monkeypatch.setattr(
        nightly_monitor,
        "check_nightly_freshness",
        lambda max_age_hours, now=None: {
            "status": "alert",
            "alerts": [{"job": "kindle", "message": "kindle stale"}],
            "jobs": {},
        },
    )
    monkeypatch.setattr(
        nightly_monitor,
        "post_slack_alert",
        lambda webhook_url, payload: sent.append((webhook_url, payload)) or True,
    )

    exit_code = nightly_monitor.main(["--slack-webhook-url", "https://hooks.test/x"])

    assert exit_code == 1
    assert sent[0][0] == "https://hooks.test/x"
    assert sent[0][1]["alerts"][0]["message"] == "kindle stale"
