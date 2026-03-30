from config import settings


def test_default_auth_cookie_secure_is_true_on_railway(monkeypatch):
    monkeypatch.delenv("AUTH_COOKIE_SECURE", raising=False)
    monkeypatch.setenv("RAILWAY_ENVIRONMENT", "production")

    assert settings._default_auth_cookie_secure() is True


def test_default_auth_cookie_secure_is_false_locally(monkeypatch):
    monkeypatch.delenv("AUTH_COOKIE_SECURE", raising=False)
    monkeypatch.delenv("RAILWAY_ENVIRONMENT", raising=False)
    monkeypatch.delenv("RAILWAY_PROJECT_ID", raising=False)

    assert settings._default_auth_cookie_secure() is False


def test_default_instagram_mode_is_disabled_when_unset(monkeypatch):
    monkeypatch.delenv("INSTAGRAM_MODE", raising=False)

    assert settings._default_instagram_mode() == "disabled"


def test_default_instagram_mode_uses_env_override(monkeypatch):
    monkeypatch.setenv("INSTAGRAM_MODE", "keyword_only")

    assert settings._default_instagram_mode() == "keyword_only"
