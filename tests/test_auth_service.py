from api.auth import service
from api.auth.service import _row_to_user


def test_session_cleanup_defaults_are_tuned_for_low_traffic():
    assert service._SESSION_CLEANUP_SAMPLE_RATE == 0.1
    assert service._SESSION_CLEANUP_MIN_INTERVAL_SECONDS == 60


def test_row_to_user_exposes_auth_flags():
    user = _row_to_user(
        {
            "id": 7,
            "username": "owner",
            "must_change_password": True,
            "is_admin": True,
            "is_active": True,
        }
    )

    assert user["username"] == "owner"
    assert user["must_change_password"] is True
    assert user["is_admin"] is True


def test_get_user_by_session_token_hashes_once_and_skips_cleanup_when_not_due(
    monkeypatch,
):
    hash_calls: list[str] = []
    writes: list[tuple[str, list | None]] = []

    monkeypatch.setattr(service, "_should_cleanup_expired_sessions", lambda: False)
    monkeypatch.setattr(
        service,
        "hash_session_token",
        lambda token: hash_calls.append(token) or "hashed-token",
    )
    monkeypatch.setattr(
        service,
        "_safe_query",
        lambda sql, params=None: [
            {
                "id": 1,
                "username": "owner",
                "must_change_password": False,
                "is_admin": True,
                "is_active": True,
            }
        ],
    )
    monkeypatch.setattr(
        service,
        "_safe_write",
        lambda sql, params=None: writes.append((sql, params)) or [],
    )

    user = service.get_user_by_session_token("session-token")

    assert user == {
        "id": 1,
        "username": "owner",
        "must_change_password": False,
        "is_admin": True,
        "is_active": True,
    }
    assert hash_calls == ["session-token"]
    assert len(writes) == 1
    assert "last_seen_at" in writes[0][0]
