from fastapi.testclient import TestClient

import api.app as app_mod
from api.app import app


def test_default_auth_required_is_false_under_pytest_even_when_env_enabled(
    monkeypatch,
):
    monkeypatch.setenv("APP_AUTH_ENABLED", "true")

    assert app_mod._default_auth_required() is False


def test_protected_api_requires_session_cookie(monkeypatch):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", True)

    client = TestClient(app)
    response = client.get("/api/auth/me")

    assert response.status_code == 401


def test_protected_api_allows_valid_session(monkeypatch):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", True)
    monkeypatch.setattr(
        app_mod,
        "resolve_current_user",
        lambda request: {
            "id": 1,
            "username": "owner",
            "is_admin": True,
            "is_active": True,
            "must_change_password": False,
        },
    )

    client = TestClient(app)
    response = client.get("/api/auth/me")

    assert response.status_code == 200
    assert response.json()["user"]["username"] == "owner"


def test_healthz_bypasses_authentication(monkeypatch):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", True)
    monkeypatch.setattr(
        app_mod,
        "resolve_current_user",
        lambda request: (_ for _ in ()).throw(
            AssertionError("should not resolve user")
        ),
    )

    client = TestClient(app)
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_startup_bootstrap_runs_when_auth_and_env_are_enabled(monkeypatch):
    called = {"bootstrap": False}

    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", True)
    monkeypatch.setattr(app_mod, "bootstrap_admin_configured", lambda: True)
    monkeypatch.setattr(
        app_mod,
        "ensure_bootstrap_admin",
        lambda: called.__setitem__("bootstrap", True),
    )

    app_mod._bootstrap_admin_on_startup()

    assert called["bootstrap"] is True
