from api.auth.service import _row_to_user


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
