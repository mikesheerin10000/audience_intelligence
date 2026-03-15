from fastapi.testclient import TestClient

import api.app as app_mod
from api.app import app
from api.routes import auth as auth_route


def test_login_sets_session_cookie(monkeypatch):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", True)
    monkeypatch.setattr(auth_route, "ensure_bootstrap_admin", lambda: None)
    monkeypatch.setattr(
        auth_route,
        "get_user_by_username",
        lambda username: {
            "id": 1,
            "username": username,
            "password_hash": "stored-hash",
            "must_change_password": True,
            "is_admin": True,
            "is_active": True,
        },
    )
    monkeypatch.setattr(auth_route, "verify_password", lambda password, encoded: True)
    monkeypatch.setattr(auth_route, "create_session", lambda **kwargs: "session-token")
    monkeypatch.setattr(auth_route, "touch_last_login", lambda user_id: None)

    client = TestClient(app)
    response = client.post(
        "/api/auth/login",
        json={"username": "owner", "password": "temp-pass"},
    )

    assert response.status_code == 200
    assert "set-cookie" in response.headers
    assert response.json()["user"]["must_change_password"] is True


def test_change_password_requires_authenticated_user(monkeypatch):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", True)

    client = TestClient(app)
    response = client.post(
        "/api/auth/change-password",
        json={"current_password": "x", "new_password": "new-password-123"},
    )

    assert response.status_code == 401
