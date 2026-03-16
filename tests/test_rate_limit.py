import time

import pytest
from fastapi.testclient import TestClient

import api.app as app_mod
from api.app import app
from api.routes import auth as auth_route


@pytest.fixture(autouse=True)
def reset_rate_state():
    app_mod._rate_buckets.clear()
    app_mod._rate_last_prune = 0.0
    yield
    app_mod._rate_buckets.clear()
    app_mod._rate_last_prune = 0.0


class TestRateLimiting:
    def test_allows_requests_under_limit(self, monkeypatch):
        monkeypatch.setattr(app_mod, "_RATE_LIMIT_RPM", 5)
        client = TestClient(app)
        for _ in range(5):
            resp = client.get("/healthz")
            assert resp.status_code == 200

    def test_blocks_after_limit(self, monkeypatch):
        monkeypatch.setattr(app_mod, "_RATE_LIMIT_RPM", 3)
        client = TestClient(app)
        for _ in range(3):
            resp = client.get("/healthz")
            assert resp.status_code == 200
        resp = client.get("/healthz")
        assert resp.status_code == 429

    def test_disabled_when_zero(self, monkeypatch):
        monkeypatch.setattr(app_mod, "_RATE_LIMIT_RPM", 0)
        client = TestClient(app)
        for _ in range(20):
            resp = client.get("/healthz")
            assert resp.status_code == 200

    def test_login_endpoint_has_tighter_limit(self, monkeypatch):
        monkeypatch.setattr(app_mod, "_RATE_LIMIT_RPM", 120)
        monkeypatch.setattr(app_mod, "_AUTH_LOGIN_RATE_LIMIT_RPM", 2)
        monkeypatch.setattr(
            auth_route,
            "get_user_by_username",
            lambda username: {
                "id": 1,
                "username": username,
                "password_hash": "stored-hash",
                "must_change_password": False,
                "is_admin": True,
                "is_active": True,
            },
        )
        monkeypatch.setattr(
            auth_route, "verify_password", lambda password, encoded: True
        )
        monkeypatch.setattr(
            auth_route, "create_session", lambda **kwargs: "session-token"
        )
        monkeypatch.setattr(auth_route, "touch_last_login", lambda user_id: None)

        client = TestClient(app)

        for _ in range(2):
            resp = client.post(
                "/api/auth/login",
                json={"username": "owner", "password": "valid-pass-123"},
            )
            assert resp.status_code == 200

        resp = client.post(
            "/api/auth/login",
            json={"username": "owner", "password": "valid-pass-123"},
        )
        assert resp.status_code == 429


class TestBucketPruning:
    def test_empty_buckets_pruned(self, monkeypatch):
        monkeypatch.setattr(app_mod, "_RATE_LIMIT_RPM", 100)
        monkeypatch.setattr(app_mod, "_RATE_PRUNE_INTERVAL", 0)
        app_mod._rate_buckets["old_ip"] = [time.monotonic() - 120]
        client = TestClient(app)
        client.get("/healthz")
        assert "old_ip" not in app_mod._rate_buckets


class TestProxyHeaders:
    def test_uses_forwarded_for_when_trusted(self, monkeypatch):
        monkeypatch.setattr(app_mod, "_TRUST_PROXY_HEADERS", True)
        monkeypatch.setattr(app_mod, "_RATE_LIMIT_RPM", 2)
        client = TestClient(app)

        for _ in range(2):
            resp = client.get("/healthz", headers={"X-Forwarded-For": "1.2.3.4"})
            assert resp.status_code == 200
        resp = client.get("/healthz", headers={"X-Forwarded-For": "1.2.3.4"})
        assert resp.status_code == 429
        resp = client.get("/healthz", headers={"X-Forwarded-For": "5.6.7.8"})
        assert resp.status_code == 200

    def test_ignores_forwarded_for_when_untrusted(self, monkeypatch):
        monkeypatch.setattr(app_mod, "_TRUST_PROXY_HEADERS", False)
        monkeypatch.setattr(app_mod, "_RATE_LIMIT_RPM", 2)
        client = TestClient(app)

        for _ in range(2):
            resp = client.get("/healthz", headers={"X-Forwarded-For": "1.2.3.4"})
            assert resp.status_code == 200
        resp = client.get("/healthz", headers={"X-Forwarded-For": "9.9.9.9"})
        assert resp.status_code == 429
