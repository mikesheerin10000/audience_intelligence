from fastapi.testclient import TestClient

import api.app as app_mod
from api.app import app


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
