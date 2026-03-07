import json

import pytest
from fastapi.testclient import TestClient

from api.app import app
from db.connection import execute_query, execute_write

client = TestClient(app)

CONFIG_KEY = "digest_settings"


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


@pytest.fixture(autouse=True)
def clean_config():
    _clear_config()
    yield
    _clear_config()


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
