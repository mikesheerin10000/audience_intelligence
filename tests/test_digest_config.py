import datetime
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.app import app
from api.auth import service as auth_service
from api.routes import digest as digest_routes
from db.connection import execute_query, execute_write

client = TestClient(app)

DEFAULT_USER = {
    "id": 1,
    "username": "owner",
    "must_change_password": False,
    "is_admin": True,
    "is_active": True,
}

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
def clean_config(monkeypatch):
    monkeypatch.setattr(
        digest_routes,
        "require_current_user",
        lambda request: DEFAULT_USER.copy(),
        raising=False,
    )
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
        assert not any(
            item["email_address"] == "weekly@example.com" for item in daily_list
        )
        assert any(
            item["email_address"] == "weekly@example.com" for item in weekly_list
        )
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
        _write_raw({"slack_webhook_url": "https://hooks.slack.com/shared"})
        monkeypatch.setattr(
            digest_routes,
            "require_current_user",
            lambda request: {"id": user_id},
            raising=False,
        )
        resp = client.get("/api/digest/config")
        assert resp.status_code == 200
        body = resp.json()
        expected_keys = {
            "email_address",
            "digest_email_enabled",
            "alert_email_enabled",
            "frequency",
        }
        assert set(body.keys()) == expected_keys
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

    def test_post_digest_config_disables_email_toggles_without_address(
        self, monkeypatch
    ):
        user_id = _insert_user("charlie")
        monkeypatch.setattr(
            digest_routes,
            "require_current_user",
            lambda request: {"id": user_id},
            raising=False,
        )
        resp = client.post(
            "/api/digest/config",
            json={
                "email_address": "   ",
                "digest_email_enabled": True,
                "alert_email_enabled": True,
                "frequency": "daily",
            },
        )
        assert resp.status_code == 200
        rows = execute_query(
            "SELECT digest_email_enabled, alert_email_enabled FROM user_notification_settings WHERE user_id = %s",
            [user_id],
        )
        assert rows[0]["digest_email_enabled"] is False
        assert rows[0]["alert_email_enabled"] is False

    def test_get_digest_config_hides_slack_fields(self):
        _write_raw(
            {"slack_webhook_url": "https://hooks.slack.com/test", "slack_enabled": True}
        )
        resp = client.get("/api/digest/config")
        assert resp.status_code == 200
        body = resp.json()
        assert "slack_enabled" not in body
        assert "slack_webhook_source" not in body

    def test_partial_update_preserves_existing_email_settings(self, monkeypatch):
        user_id = _insert_user("partial")
        _upsert_user_notification_settings(
            user_id,
            email_address="partial@example.com",
            digest_email_enabled=True,
            alert_email_enabled=True,
            frequency="weekly",
        )
        _write_raw(
            {
                "slack_webhook_url": "https://hooks.slack.com/source",
                "slack_enabled": True,
            }
        )
        monkeypatch.setattr(
            digest_routes,
            "require_current_user",
            lambda request: {"id": user_id},
            raising=False,
        )
        resp = client.post(
            "/api/digest/config",
            json={
                "slack_enabled": False,
                "slack_webhook_url": "https://hooks.slack.com/updated",
            },
        )
        assert resp.status_code == 200
        rows = execute_query(
            "SELECT email_address, digest_email_enabled, alert_email_enabled, frequency FROM user_notification_settings WHERE user_id = %s",
            [user_id],
        )
        assert rows
        assert rows[0]["email_address"] == "partial@example.com"
        assert rows[0]["digest_email_enabled"] is True
        assert rows[0]["alert_email_enabled"] is True
        assert rows[0]["frequency"] == "weekly"

    def test_post_digest_config_preserves_slack_state_when_omitted(self):
        _write_raw(
            {"slack_enabled": True, "slack_webhook_url": "https://hooks.slack.com/keep"}
        )
        resp = client.post(
            "/api/digest/config",
            json={
                "email_address": "owner@example.com",
                "digest_email_enabled": False,
                "alert_email_enabled": False,
                "frequency": "daily",
            },
        )
        assert resp.status_code == 200
        raw = _read_raw()
        assert raw["slack_enabled"] is True
        assert raw["slack_webhook_url"] == "https://hooks.slack.com/keep"

    def test_post_digest_config_invalid_slack_does_not_persist_user_settings(
        self, monkeypatch
    ):
        user_id = _insert_user("grace")
        monkeypatch.setattr(
            digest_routes,
            "require_current_user",
            lambda request: {"id": user_id},
            raising=False,
        )
        resp = client.post(
            "/api/digest/config",
            json={
                "email_address": "grace@example.com",
                "digest_email_enabled": True,
                "alert_email_enabled": True,
                "slack_enabled": True,
                "slack_webhook_url": "http://hooks.slack.com/insecure",
                "frequency": "daily",
            },
        )
        assert resp.status_code == 422
        rows = execute_query(
            "SELECT email_address FROM user_notification_settings WHERE user_id = %s",
            [user_id],
        )
        assert not rows


# Tri-state save: null (preserve), "" (clear), "https://..." (set)
# ---------------------------------------------------------------------------


class TestWebhookTriStateSave:
    def test_null_preserves_existing(self):
        _write_raw({"slack_webhook_url": "https://hooks.slack.com/original"})
        resp = client.post(
            "/api/digest/config",
            json={
                "email_address": "",
                "digest_email_enabled": False,
                "alert_email_enabled": False,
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
                "email_address": "",
                "digest_email_enabled": False,
                "alert_email_enabled": False,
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
                "email_address": "",
                "digest_email_enabled": False,
                "alert_email_enabled": False,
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
                "email_address": "",
                "digest_email_enabled": False,
                "alert_email_enabled": False,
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
                "email_address": "",
                "digest_email_enabled": False,
                "alert_email_enabled": False,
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
                "email_address": "",
                "digest_email_enabled": False,
                "alert_email_enabled": False,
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
                "email_address": "",
                "digest_email_enabled": False,
                "alert_email_enabled": False,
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
                "email_address": "",
                "digest_email_enabled": False,
                "alert_email_enabled": False,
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
                "email_address": "",
                "digest_email_enabled": False,
                "alert_email_enabled": False,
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
                "email_address": "",
                "digest_email_enabled": False,
                "alert_email_enabled": False,
                "slack_enabled": False,
                "slack_webhook_url": "   ",
                "frequency": "daily",
            },
        )
        assert resp.status_code == 200
        raw = _read_raw()
        assert raw["slack_webhook_url"] == ""


class TestDigestSend:
    def test_send_digest_now_uses_current_user_settings(self, monkeypatch):
        user_id = _insert_user("sender")
        _upsert_user_notification_settings(
            user_id,
            email_address="sender@example.com",
            digest_email_enabled=True,
            alert_email_enabled=False,
            frequency="daily",
        )
        other_id = _insert_user("other")
        _upsert_user_notification_settings(
            other_id,
            email_address="other@example.com",
            digest_email_enabled=True,
            alert_email_enabled=False,
            frequency="daily",
        )
        _write_raw(
            {
                "email_enabled": True,
                "email_to": "legacy@example.com",
                "slack_enabled": False,
                "slack_webhook_url": "",
            }
        )
        monkeypatch.setattr(
            digest_routes,
            "require_current_user",
            lambda request: {"id": user_id},
            raising=False,
        )
        sent = []

        def fake_send_email(to_addr, subject, html, text):
            sent.append(to_addr)
            return True

        monkeypatch.setattr(digest_routes, "send_email_digest", fake_send_email)
        resp = client.post("/api/digest/send?force=true")
        assert resp.status_code == 200
        assert resp.json()["email_sent"] is True
        assert sent == ["sender@example.com"]

    def test_send_digest_now_skips_weekly_when_not_monday(self, monkeypatch):
        user_id = _insert_user("weekly")
        _upsert_user_notification_settings(
            user_id,
            email_address="weekly@example.com",
            digest_email_enabled=True,
            alert_email_enabled=False,
            frequency="weekly",
        )
        monkeypatch.setattr(
            digest_routes,
            "require_current_user",
            lambda request: {"id": user_id},
            raising=False,
        )

        class StaticDate:
            _today = datetime.date(2026, 3, 28)

            @classmethod
            def today(cls):
                return cls._today

        monkeypatch.setattr(digest_routes, "date", StaticDate)
        resp = client.post("/api/digest/send")
        assert resp.status_code == 200
        assert resp.json()["skipped"] is True
        assert resp.json()["email_sent"] is False

    def test_send_digest_now_respects_disabled_email(self, monkeypatch):
        user_id = _insert_user("disabled")
        _upsert_user_notification_settings(
            user_id,
            email_address="",
            digest_email_enabled=False,
            alert_email_enabled=False,
            frequency="daily",
        )
        monkeypatch.setattr(
            digest_routes,
            "require_current_user",
            lambda request: {"id": user_id},
            raising=False,
        )
        called = []

        def fake_send_email(*args, **kwargs):
            called.append(args)
            return True

        monkeypatch.setattr(digest_routes, "send_email_digest", fake_send_email)
        resp = client.post("/api/digest/send?force=true")
        assert resp.status_code == 200
        assert resp.json()["email_sent"] is False
        assert called == []

    def test_send_digest_now_ignores_other_users(self, monkeypatch):
        user_id = _insert_user("isolate")
        _upsert_user_notification_settings(
            user_id,
            email_address="isolate@example.com",
            digest_email_enabled=True,
            alert_email_enabled=False,
            frequency="daily",
        )
        other_id = _insert_user("extra")
        _upsert_user_notification_settings(
            other_id,
            email_address="extra@example.com",
            digest_email_enabled=True,
            alert_email_enabled=False,
            frequency="daily",
        )
        monkeypatch.setattr(
            digest_routes,
            "require_current_user",
            lambda request: {"id": user_id},
            raising=False,
        )
        sent = []

        def fake_send_email(to_addr, subject, html, text):
            sent.append(to_addr)
            return True

        monkeypatch.setattr(digest_routes, "send_email_digest", fake_send_email)
        resp = client.post("/api/digest/send?force=true")
        assert resp.status_code == 200
        assert resp.json()["email_sent"] is True
        assert sent == ["isolate@example.com"]
