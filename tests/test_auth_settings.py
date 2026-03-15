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
