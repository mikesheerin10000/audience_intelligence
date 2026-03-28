from jobs import daily_discovery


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
