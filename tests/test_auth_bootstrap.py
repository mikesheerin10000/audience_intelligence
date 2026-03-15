from api.auth.bootstrap import should_bootstrap_admin


def test_bootstrap_only_runs_without_existing_admins(monkeypatch):
    monkeypatch.setenv("BOOTSTRAP_ADMIN_USERNAME", "owner")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "temp-pass")

    assert should_bootstrap_admin(admin_count=0) is True
    assert should_bootstrap_admin(admin_count=1) is False
