import pytest

from api.auth import bootstrap


def test_bootstrap_only_runs_without_existing_admins(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_ADMIN_USERNAME", "owner")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "temp-pass")

    assert bootstrap.should_bootstrap_admin(admin_count=0) is True
    assert bootstrap.should_bootstrap_admin(admin_count=1) is False


def test_bootstrap_rejects_short_password(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_ADMIN_USERNAME", "owner")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "short")
    monkeypatch.setattr(bootstrap, "count_admin_users", lambda: 0)
    monkeypatch.setattr(
        bootstrap,
        "create_user",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("should not create user")
        ),
    )

    with pytest.raises(RuntimeError, match="BOOTSTRAP_ADMIN_PASSWORD"):
        bootstrap.ensure_bootstrap_admin()
