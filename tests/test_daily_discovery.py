from datetime import date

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
