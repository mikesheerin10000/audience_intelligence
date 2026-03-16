import pytest
from fastapi.testclient import TestClient

import api.app as app_mod
from api.app import app
from api.routes import auth as auth_route


def test_login_sets_session_cookie(monkeypatch):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", True)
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


def test_password_validation_preserves_whitespace():
    assert auth_route._require_reasonable_password("  pass 12  ") == "  pass 12  "


def test_password_validation_rejects_short_input():
    with pytest.raises(auth_route.HTTPException) as exc_info:
        auth_route._require_reasonable_password("short")

    assert exc_info.value.status_code == 422


def test_login_rejects_deactivated_user(monkeypatch):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", True)
    monkeypatch.setattr(
        auth_route,
        "get_user_by_username",
        lambda username: {
            "id": 1,
            "username": username,
            "password_hash": "stored-hash",
            "must_change_password": False,
            "is_admin": False,
            "is_active": False,
        },
    )
    monkeypatch.setattr(auth_route, "verify_password", lambda password, encoded: True)

    client = TestClient(app)
    response = client.post(
        "/api/auth/login",
        json={"username": "owner", "password": "valid-pass-123"},
    )

    assert response.status_code == 401


def test_change_password_updates_password_and_clears_force_flag(monkeypatch):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", True)
    monkeypatch.setattr(
        app_mod,
        "resolve_current_user",
        lambda request: {
            "id": 1,
            "username": "owner",
            "must_change_password": True,
            "is_admin": True,
            "is_active": True,
        },
    )
    monkeypatch.setattr(
        auth_route,
        "get_user_auth_record",
        lambda user_id: {
            "id": user_id,
            "username": "owner",
            "password_hash": "stored-hash",
            "must_change_password": True,
            "is_admin": True,
            "is_active": True,
        },
    )
    monkeypatch.setattr(
        auth_route,
        "verify_password",
        lambda password, encoded: password == "current-pass",
    )
    monkeypatch.setattr(
        auth_route,
        "change_password",
        lambda user_id, new_password, must_change_password=False: {
            "id": user_id,
            "username": "owner",
            "must_change_password": must_change_password,
            "is_admin": True,
            "is_active": True,
        },
    )
    captured: dict[str, object] = {}
    monkeypatch.setattr(
        auth_route,
        "delete_other_sessions",
        lambda user_id, keep_token=None: captured.update(
            {"user_id": user_id, "keep_token": keep_token}
        ),
    )

    client = TestClient(app)
    client.cookies.set("audience_session", "keep-me")
    response = client.post(
        "/api/auth/change-password",
        json={
            "current_password": "current-pass",
            "new_password": "new-password-123",
        },
    )

    assert response.status_code == 200
    assert response.json()["user"]["must_change_password"] is False
    assert captured == {"user_id": 1, "keep_token": "keep-me"}


def test_change_password_rejects_reused_password(monkeypatch):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", True)
    monkeypatch.setattr(
        app_mod,
        "resolve_current_user",
        lambda request: {
            "id": 1,
            "username": "owner",
            "must_change_password": True,
            "is_admin": True,
            "is_active": True,
        },
    )
    monkeypatch.setattr(
        auth_route,
        "get_user_auth_record",
        lambda user_id: {
            "id": user_id,
            "username": "owner",
            "password_hash": "stored-hash",
            "must_change_password": True,
            "is_admin": True,
            "is_active": True,
        },
    )
    monkeypatch.setattr(
        auth_route,
        "verify_password",
        lambda password, encoded: True,
    )

    client = TestClient(app)
    response = client.post(
        "/api/auth/change-password",
        json={
            "current_password": "same-password-123",
            "new_password": "same-password-123",
        },
    )

    assert response.status_code == 422
    assert "different" in response.json()["detail"].lower()


def test_admin_can_create_user(monkeypatch):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", True)
    monkeypatch.setattr(
        app_mod,
        "resolve_current_user",
        lambda request: {
            "id": 1,
            "username": "owner",
            "must_change_password": False,
            "is_admin": True,
            "is_active": True,
        },
    )
    monkeypatch.setattr(
        auth_route,
        "create_user",
        lambda username, password, is_admin=False, must_change_password=True: {
            "id": 2,
            "username": username,
            "must_change_password": must_change_password,
            "is_admin": is_admin,
            "is_active": True,
        },
    )

    client = TestClient(app)
    response = client.post(
        "/api/auth/users",
        json={
            "username": "teammate",
            "temporary_password": "temp-pass-123",
            "is_admin": False,
        },
    )

    assert response.status_code == 200
    assert response.json()["user"] == {
        "id": 2,
        "username": "teammate",
        "must_change_password": True,
        "is_admin": False,
        "is_active": True,
    }
