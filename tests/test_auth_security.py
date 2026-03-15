from api.auth.security import (
    hash_password,
    hash_session_token,
    mint_session_token,
    verify_password,
)


def test_password_round_trip():
    hashed = hash_password("temporary-pass")

    assert hashed != "temporary-pass"
    assert verify_password("temporary-pass", hashed) is True
    assert verify_password("wrong-pass", hashed) is False


def test_session_token_hash_is_stable():
    token = mint_session_token()

    assert hash_session_token(token) == hash_session_token(token)
