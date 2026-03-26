from fastapi.testclient import TestClient

import api.app as app_mod
from api.app import app


def test_health_sources_reuses_cached_payload(monkeypatch):
    calls = {"count": 0}
    now = {"value": 1000.0}

    def fake_monotonic():
        return now["value"]

    def fake_query(query: str):
        calls["count"] += 1
        if "FROM signal_snapshot" in query:
            return [
                {
                    "source": "kindle",
                    "last_date": "2026-03-18",
                    "last_capture": "2026-03-18 10:00:00",
                }
            ]
        return []

    monkeypatch.setattr(app_mod.time, "monotonic", fake_monotonic)
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", False)
    monkeypatch.setattr(app_mod, "_HEALTH_SOURCES_CACHE_TTL_S", 60.0)
    monkeypatch.setattr(app_mod, "_query_health_sources", fake_query)
    app_mod.clear_health_sources_cache()

    client = TestClient(app)

    first = client.get("/api/health/sources")
    second = client.get("/api/health/sources")

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()
    assert calls["count"] == 4


def test_health_sources_instagram_keyword_daily(monkeypatch):
    def fake_query(query: str):
        if "FROM signal_snapshot" in query:
            return []
        if "instagram_hashtag_group" in query:
            return [
                {
                    "last_date": "2026-03-20",
                    "last_capture": "2026-03-20 09:00:00",
                }
            ]
        return []

    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", False)
    monkeypatch.setattr(app_mod, "_query_health_sources", fake_query)
    app_mod.clear_health_sources_cache()

    client = TestClient(app)
    resp = client.get("/api/health/sources")
    assert resp.status_code == 200
    data = resp.json()
    assert data["sources"]["instagram"]["last_date"] == "2026-03-20"


def test_health_sources_supports_gzip(monkeypatch):
    def fake_query(query: str):
        if "FROM signal_snapshot" in query:
            return [
                {
                    "source": f"source_{idx}",
                    "last_date": "2026-03-18",
                    "last_capture": "2026-03-18 10:00:00",
                }
                for idx in range(40)
            ]
        return []

    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", False)
    monkeypatch.setattr(app_mod, "_query_health_sources", fake_query)
    app_mod.clear_health_sources_cache()

    client = TestClient(app)
    response = client.get(
        "/api/health/sources",
        headers={"Accept-Encoding": "gzip"},
    )

    assert response.status_code == 200
    assert response.headers["content-encoding"] == "gzip"
