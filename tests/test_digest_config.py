import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.app import app
from api.auth import service as auth_service
from api.routes import digest as digest_routes
from db.connection import execute_query, execute_write

client = TestClient(app)

CONFIG_KEY = "digest_settings"

MIGRATION_SQL_PATH = Path("db/migrations/023_user_notification_settings.sql")
MIGRATION_SQL = MIGRATION_SQL_PATH.read_text()


def _clear_config():
    execute_write("DELETE FROM app_config WHERE config_key = %s", [CONFIG_KEY])


def _read_raw() -> dict | None:
    rows = execute_query(
        "SELECT config_value FROM app_config WHERE config_key = %s", [CONFIG_KEY]
    )
    if rows:
        return json.loads(rows[0]["config_value"])
    return None


def _write_raw(cfg: dict):
    execute_write(
        """
        INSERT INTO app_config (config_key, config_value, updated_at)
        VALUES (%s, %s, NOW())
        ON CONFLICT (config_key) DO UPDATE
        SET config_value = EXCLUDED.config_value, updated_at = NOW()
        """,
        [CONFIG_KEY, json.dumps(cfg)],
    )


def _clear_user_notification_settings():
    execute_write(MIGRATION_SQL, [])
    execute_write("DELETE FROM user_notification_settings", [])


def _insert_user(username: str, *, is_admin: bool = False) -> int:
    rows = execute_write(
        """
        INSERT INTO user_account (
            username,
            password_hash,
            must_change_password,
            is_admin,
            is_active,
            created_at,
            updated_at
        )
        VALUES (%s, %s, FALSE, %s, TRUE, NOW(), NOW())
        ON CONFLICT (username) DO UPDATE
        SET updated_at = NOW()
        RETURNING id
        """,
        [username, "placeholder-hash", is_admin],
    )
    return int(rows[0]["id"])


def _upsert_user_notification_settings(
    user_id: int,
    *,
    email_address: str,
    digest_email_enabled: bool,
    alert_email_enabled: bool,
    frequency: str,
):
    execute_write(
        """
        INSERT INTO user_notification_settings (
            user_id,
            email_address,
            digest_email_enabled,
            alert_email_enabled,
            frequency,
            created_at,
            updated_at
        )
        VALUES (%s, %s, %s, %s, %s, NOW(), NOW())
        ON CONFLICT (user_id) DO UPDATE
        SET email_address = EXCLUDED.email_address,
            digest_email_enabled = EXCLUDED.digest_email_enabled,
            alert_email_enabled = EXCLUDED.alert_email_enabled,
            frequency = EXCLUDED.frequency,
            updated_at = NOW()
        """,
        [user_id, email_address, digest_email_enabled, alert_email_enabled, frequency],
    )


@pytest.fixture(autouse=True)
def clean_config():
    _clear_config()
    _clear_user_notification_settings()
    yield
    _clear_config()
    _clear_user_notification_settings()


class TestNotificationServiceHelpers:
    def test_get_user_notification_settings_defaults(self):
        user_id = _insert_user("helper_user")
        settings = auth_service.get_user_notification_settings(user_id)
        assert settings["email_address"] == ""
        assert settings["digest_email_enabled"] is False
        assert settings["alert_email_enabled"] is False
        assert settings["frequency"] == "daily"

    def test_upsert_user_notification_settings_and_list_alert_recipients(self):
        user_id = _insert_user("recipient")
        auth_service.upsert_user_notification_settings(
            user_id,
            email_address="notify@example.com",
            digest_email_enabled=True,
            alert_email_enabled=True,
            frequency="daily",
        )
        recipients = auth_service.list_alert_email_recipients()
        assert "notify@example.com" in recipients

    def test_list_digest_recipients_respects_frequency(self):
        user_id = _insert_user("weekly_user")
        auth_service.upsert_user_notification_settings(
            user_id,
            email_address="weekly@example.com",
            digest_email_enabled=True,
            alert_email_enabled=False,
            frequency="weekly",
        )
        daily_list = auth_service.list_digest_email_recipients("daily")
        weekly_list = auth_service.list_digest_email_recipients("weekly")
        assert not any(item["email_address"] == "weekly@example.com" for item in daily_list)
        assert any(item["email_address"] == "weekly@example.com" for item in weekly_list)
        assert all(item["frequency"] == "weekly" for item in weekly_list)

    def test_frequency_normalization(self):
        user_id = _insert_user("freq_user")
        auth_service.upsert_user_notification_settings(
            user_id,
            email_address="freq@example.com",
            digest_email_enabled=True,
            alert_email_enabled=False,
            frequency="MONTHLY",
        )
        rows = execute_query(
            "SELECT frequency FROM user_notification_settings WHERE user_id = %s",
            [user_id],
        )
        assert rows[0]["frequency"] == "daily"

    def test_upsert_updates_row(self):
        user_id = _insert_user("update_user")
        auth_service.upsert_user_notification_settings(
            user_id,
            email_address="first@example.com",
            digest_email_enabled=True,
            alert_email_enabled=False,
            frequency="daily",
        )
        auth_service.upsert_user_notification_settings(
            user_id,
            email_address="second@example.com",
            digest_email_enabled=False,
            alert_email_enabled=True,
            frequency="weekly",
        )
        rows = execute_query(
            "SELECT email_address, digest_email_enabled, alert_email_enabled, frequency FROM user_notification_settings WHERE user_id = %s",
            [user_id],
        )
        assert rows[0]["email_address"] == "second@example.com"
        assert rows[0]["digest_email_enabled"] is False
        assert rows[0]["alert_email_enabled"] is True
        assert rows[0]["frequency"] == "weekly"

    def test_blank_email_disables_flags(self):
        user_id = _insert_user("blank_user")
        auth_service.upsert_user_notification_settings(
            user_id,
            email_address="   ",
            digest_email_enabled=True,
            alert_email_enabled=True,
            frequency="daily",
        )
        rows = execute_query(
            "SELECT digest_email_enabled, alert_email_enabled FROM user_notification_settings WHERE user_id = %s",
            [user_id],
        )
        assert rows[0]["digest_email_enabled"] is False
        assert rows[0]["alert_email_enabled"] is False


class TestUserNotificationSettings:
    def test_get_digest_config_returns_current_user_settings(self, monkeypatch):
        user_id = _insert_user("alice")
        _upsert_user_notification_settings(
            user_id,
            email_address="alice@example.com",
            digest_email_enabled=True,
            alert_email_enabled=False,
            frequency="weekly",
        )
        _write_raw(
            {
                "email_enabled": True,
                "email_to": "shared@example.com",
                "frequency": "daily",
            }
        )
        monkeypatch.setattr(
            digest_routes,
            "require_current_user",
            lambda request: {"id": user_id},
            raising=False,
        )
        resp = client.get("/api/digest/config")
        assert resp.status_code == 200
        body = resp.json()
        assert body["email_address"] == "alice@example.com"
        assert body["digest_email_enabled"] is True
        assert body["alert_email_enabled"] is False
        assert body["frequency"] == "weekly"

    def test_post_digest_config_updates_only_current_user(self, monkeypatch):
        user_id = _insert_user("bob")
        _insert_user("eve")  # another user to ensure isolation
        monkeypatch.setattr(
            digest_routes,
            "require_current_user",
            lambda request: {"id": user_id},
            raising=False,
        )
        resp = client.post(
            "/api/digest/config",
            json={
                "email_address": "bob@example.com",
                "digest_email_enabled": True,
                "alert_email_enabled": True,
                "frequency": "daily",
            },
        )
        assert resp.status_code == 200
        rows = execute_query(
            "SELECT email_address, digest_email_enabled, alert_email_enabled FROM user_notification_settings WHERE user_id = %s",
            [user_id],
        )
        assert rows
        assert rows[0]["email_address"] == "bob@example.com"
        assert rows[0]["digest_email_enabled"] is True
        assert rows[0]["alert_email_enabled"] is True
# ---------------------------------------------------------------------------
# Source detection: none / db / env
# ---------------------------------------------------------------------------


class TestWebhookSourceDetection:
    def test_source_none_when_no_db_and_no_env(self, monkeypatch):
        monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
        resp = client.get("/api/digest/config")
        assert resp.status_code == 200
        assert resp.json()["slack_webhook_source"] == "none"

    def test_source_env_when_env_set(self, monkeypatch):
        monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/test")
        resp = client.get("/api/digest/config")
        assert resp.status_code == 200
        assert resp.json()["slack_webhook_source"] == "env"

    def test_source_db_when_saved(self, monkeypatch):
        monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
        _write_raw({"slack_webhook_url": "https://hooks.slack.com/saved"})
        resp = client.get("/api/digest/config")
        assert resp.status_code == 200
        assert resp.json()["slack_webhook_source"] == "db"

    def test_db_takes_precedence_over_env(self, monkeypatch):
        monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/env")
        _write_raw({"slack_webhook_url": "https://hooks.slack.com/db"})
        resp = client.get("/api/digest/config")
        assert resp.status_code == 200
        assert resp.json()["slack_webhook_source"] == "db"

    def test_no_webhook_secret_in_response(self, monkeypatch):
        monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/secret")
        _write_raw({"slack_webhook_url": "https://hooks.slack.com/db-secret"})
        resp = client.get("/api/digest/config")
        body = resp.json()
        assert "slack_webhook_url" not in body
        body_str = json.dumps(body)
        assert "secret" not in body_str
        assert "hooks.slack.com" not in body_str


# ---------------------------------------------------------------------------
# Tri-state save: null (preserve), "" (clear), "https://..." (set)
# ---------------------------------------------------------------------------


class TestWebhookTriStateSave:
    def test_null_preserves_existing(self):
        _write_raw({"slack_webhook_url": "https://hooks.slack.com/original"})
        resp = client.post(
            "/api/digest/config",
            json={
                "email_enabled": False,
                "email_to": "",
                "slack_enabled": True,
                "slack_webhook_url": None,
                "frequency": "daily",
            },
        )
        assert resp.status_code == 200
        raw = _read_raw()
        assert raw["slack_webhook_url"] == "https://hooks.slack.com/original"

    def test_omitted_field_preserves_existing(self):
        _write_raw({"slack_webhook_url": "https://hooks.slack.com/keep"})
        resp = client.post(
            "/api/digest/config",
            json={
                "email_enabled": False,
                "email_to": "",
                "slack_enabled": True,
                "frequency": "daily",
            },
        )
        assert resp.status_code == 200
        raw = _read_raw()
        assert raw["slack_webhook_url"] == "https://hooks.slack.com/keep"

    def test_empty_string_clears_webhook(self):
        _write_raw({"slack_webhook_url": "https://hooks.slack.com/to-clear"})
        resp = client.post(
            "/api/digest/config",
            json={
                "email_enabled": False,
                "email_to": "",
                "slack_enabled": False,
                "slack_webhook_url": "",
                "frequency": "daily",
            },
        )
        assert resp.status_code == 200
        raw = _read_raw()
        assert raw["slack_webhook_url"] == ""

    def test_new_url_replaces_existing(self):
        _write_raw({"slack_webhook_url": "https://hooks.slack.com/old"})
        resp = client.post(
            "/api/digest/config",
            json={
                "email_enabled": False,
                "email_to": "",
                "slack_enabled": True,
                "slack_webhook_url": "https://hooks.slack.com/new",
                "frequency": "daily",
            },
        )
        assert resp.status_code == 200
        raw = _read_raw()
        assert raw["slack_webhook_url"] == "https://hooks.slack.com/new"

    def test_new_url_when_none_existed(self):
        resp = client.post(
            "/api/digest/config",
            json={
                "email_enabled": False,
                "email_to": "",
                "slack_enabled": True,
                "slack_webhook_url": "https://hooks.slack.com/first",
                "frequency": "daily",
            },
        )
        assert resp.status_code == 200
        raw = _read_raw()
        assert raw["slack_webhook_url"] == "https://hooks.slack.com/first"

    def test_null_with_no_existing_stays_empty(self):
        resp = client.post(
            "/api/digest/config",
            json={
                "email_enabled": False,
                "email_to": "",
                "slack_enabled": False,
                "slack_webhook_url": None,
                "frequency": "daily",
            },
        )
        assert resp.status_code == 200
        raw = _read_raw()
        assert raw["slack_webhook_url"] == ""


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


class TestWebhookValidation:
    def test_rejects_non_https(self):
        resp = client.post(
            "/api/digest/config",
            json={
                "email_enabled": False,
                "email_to": "",
                "slack_enabled": True,
                "slack_webhook_url": "http://hooks.slack.com/insecure",
                "frequency": "daily",
            },
        )
        assert resp.status_code == 422

    def test_whitespace_trimmed(self):
        resp = client.post(
            "/api/digest/config",
            json={
                "email_enabled": False,
                "email_to": "",
                "slack_enabled": True,
                "slack_webhook_url": "  https://hooks.slack.com/padded  ",
                "frequency": "daily",
            },
        )
        assert resp.status_code == 200
        raw = _read_raw()
        assert raw["slack_webhook_url"] == "https://hooks.slack.com/padded"

    def test_rejects_plain_text(self):
        resp = client.post(
            "/api/digest/config",
            json={
                "email_enabled": False,
                "email_to": "",
                "slack_enabled": True,
                "slack_webhook_url": "not-a-url",
                "frequency": "daily",
            },
        )
        assert resp.status_code == 422

    def test_whitespace_only_clears(self):
        _write_raw({"slack_webhook_url": "https://hooks.slack.com/existing"})
        resp = client.post(
            "/api/digest/config",
            json={
                "email_enabled": False,
                "email_to": "",
                "slack_enabled": False,
                "slack_webhook_url": "   ",
                "frequency": "daily",
            },
        )
        assert resp.status_code == 200
        raw = _read_raw()
        assert raw["slack_webhook_url"] == ""


# ---------------------------------------------------------------------------
# Source detection after state transitions
# ---------------------------------------------------------------------------


class TestSourceAfterTransitions:
    def test_source_db_after_save(self, monkeypatch):
        monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
        client.post(
            "/api/digest/config",
            json={
                "email_enabled": False,
                "email_to": "",
                "slack_enabled": True,
                "slack_webhook_url": "https://hooks.slack.com/new",
                "frequency": "daily",
            },
        )
        resp = client.get("/api/digest/config")
        assert resp.json()["slack_webhook_source"] == "db"

    def test_source_none_after_clear_no_env(self, monkeypatch):
        monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
        _write_raw({"slack_webhook_url": "https://hooks.slack.com/will-clear"})
        client.post(
            "/api/digest/config",
            json={
                "email_enabled": False,
                "email_to": "",
                "slack_enabled": False,
                "slack_webhook_url": "",
                "frequency": "daily",
            },
        )
        resp = client.get("/api/digest/config")
        assert resp.json()["slack_webhook_source"] == "none"

    def test_source_env_after_clear_with_env(self, monkeypatch):
        monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.com/fallback")
        _write_raw({"slack_webhook_url": "https://hooks.slack.com/db-override"})
        resp = client.get("/api/digest/config")
        assert resp.json()["slack_webhook_source"] == "db"

        client.post(
            "/api/digest/config",
            json={
                "email_enabled": False,
                "email_to": "",
                "slack_enabled": True,
                "slack_webhook_url": "",
                "frequency": "daily",
            },
        )
        resp = client.get("/api/digest/config")
        assert resp.json()["slack_webhook_source"] == "env"

    def test_source_db_after_replace(self, monkeypatch):
        monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
        _write_raw({"slack_webhook_url": "https://hooks.slack.com/v1"})
        client.post(
            "/api/digest/config",
            json={
                "email_enabled": False,
                "email_to": "",
                "slack_enabled": True,
                "slack_webhook_url": "https://hooks.slack.com/v2",
                "frequency": "daily",
            },
        )
        resp = client.get("/api/digest/config")
        assert resp.json()["slack_webhook_source"] == "db"
        raw = _read_raw()
        assert raw["slack_webhook_url"] == "https://hooks.slack.com/v2"
