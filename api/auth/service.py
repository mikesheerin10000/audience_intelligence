from __future__ import annotations

import random
import threading
import time
from datetime import datetime, timedelta, timezone

from api.auth.security import hash_password, hash_session_token, mint_session_token
from api.helpers import _safe_query, _safe_write
from config.settings import AUTH_SESSION_TTL_HOURS

_SESSION_CLEANUP_SAMPLE_RATE = 0.1
_SESSION_CLEANUP_MIN_INTERVAL_SECONDS = 60
_session_cleanup_last_run = 0.0
_session_cleanup_lock = threading.Lock()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_username(username: str) -> str:
    return username.strip().lower()


def _should_cleanup_expired_sessions() -> bool:
    global _session_cleanup_last_run
    now = time.monotonic()
    with _session_cleanup_lock:
        if now - _session_cleanup_last_run < _SESSION_CLEANUP_MIN_INTERVAL_SECONDS:
            return False
        if random.random() >= _SESSION_CLEANUP_SAMPLE_RATE:
            return False
        _session_cleanup_last_run = now
        return True


def _cleanup_expired_sessions() -> None:
    _safe_write("DELETE FROM user_session WHERE expires_at <= NOW()")


def _row_to_user(row: dict) -> dict:
    return {
        "id": int(row["id"]),
        "username": str(row["username"]),
        "must_change_password": bool(row["must_change_password"]),
        "is_admin": bool(row["is_admin"]),
        "is_active": bool(row["is_active"]),
    }


def count_admin_users() -> int:
    rows = _safe_query(
        "SELECT COUNT(*) AS cnt FROM user_account WHERE is_admin = TRUE AND is_active = TRUE"
    )
    if not rows:
        return 0
    return int(rows[0].get("cnt") or 0)


def get_user_by_username(username: str) -> dict | None:
    rows = _safe_query(
        """
        SELECT id, username, password_hash, must_change_password, is_admin, is_active
        FROM user_account
        WHERE username = %s
        LIMIT 1
        """,
        [_normalize_username(username)],
    )
    return rows[0] if rows else None


def get_user_auth_record(user_id: int) -> dict | None:
    rows = _safe_query(
        """
        SELECT id, username, password_hash, must_change_password, is_admin, is_active
        FROM user_account
        WHERE id = %s
        LIMIT 1
        """,
        [user_id],
    )
    return rows[0] if rows else None


def list_users() -> list[dict]:
    rows = _safe_query(
        """
        SELECT id, username, must_change_password, is_admin, is_active
        FROM user_account
        ORDER BY username
        """
    )
    return [_row_to_user(row) for row in rows]


def create_user(
    username: str,
    password: str,
    *,
    is_admin: bool = False,
    must_change_password: bool = True,
) -> dict:
    rows = _safe_write(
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
        VALUES (%s, %s, %s, %s, TRUE, NOW(), NOW())
        RETURNING id, username, must_change_password, is_admin, is_active
        """,
        [
            _normalize_username(username),
            hash_password(password),
            must_change_password,
            is_admin,
        ],
    )
    return _row_to_user(rows[0])


def touch_last_login(user_id: int) -> None:
    _safe_write(
        "UPDATE user_account SET last_login_at = NOW(), updated_at = NOW() WHERE id = %s",
        [user_id],
    )


def create_session(
    *, user_id: int, ip: str | None = None, user_agent: str | None = None
) -> str:
    token = mint_session_token()
    token_hash = hash_session_token(token)
    expires_at = _utcnow() + timedelta(hours=AUTH_SESSION_TTL_HOURS)
    _safe_write(
        """
        INSERT INTO user_session (
            user_id,
            session_token_hash,
            expires_at,
            ip,
            user_agent,
            last_seen_at,
            created_at
        )
        VALUES (%s, %s, %s, %s, %s, NOW(), NOW())
        """,
        [user_id, token_hash, expires_at, ip, user_agent],
    )
    return token


def delete_session_by_token(token: str | None) -> None:
    if not token:
        return
    _safe_write(
        "DELETE FROM user_session WHERE session_token_hash = %s",
        [hash_session_token(token)],
    )


def delete_other_sessions(user_id: int, *, keep_token: str | None = None) -> None:
    if keep_token:
        _safe_write(
            """
            DELETE FROM user_session
            WHERE user_id = %s AND session_token_hash != %s
            """,
            [user_id, hash_session_token(keep_token)],
        )
        return
    _safe_write("DELETE FROM user_session WHERE user_id = %s", [user_id])


def get_user_by_session_token(token: str | None) -> dict | None:
    if not token:
        return None
    token_hash = hash_session_token(token)
    if _should_cleanup_expired_sessions():
        _cleanup_expired_sessions()
    rows = _safe_query(
        """
        SELECT ua.id, ua.username, ua.must_change_password, ua.is_admin, ua.is_active
        FROM user_session us
        JOIN user_account ua ON ua.id = us.user_id
        WHERE us.session_token_hash = %s
          AND us.expires_at > NOW()
          AND ua.is_active = TRUE
        LIMIT 1
        """,
        [token_hash],
    )
    if not rows:
        return None
    _safe_write(
        """
        UPDATE user_session
        SET last_seen_at = NOW()
        WHERE session_token_hash = %s
        """,
        [token_hash],
    )
    return _row_to_user(rows[0])


def _normalize_email_value(value: str | None) -> str:
    return str(value or "").strip()


def _normalize_frequency_value(value: str | None) -> str:
    candidate = str(value or "daily").strip().lower()
    return candidate if candidate in ("daily", "weekly") else "daily"


def _row_to_notification_settings(row: dict) -> dict:
    return {
        "email_address": _normalize_email_value(row.get("email_address")),
        "digest_email_enabled": bool(row.get("digest_email_enabled")),
        "alert_email_enabled": bool(row.get("alert_email_enabled")),
        "frequency": _normalize_frequency_value(row.get("frequency")),
    }


def get_user_notification_settings(user_id: int) -> dict:
    rows = _safe_query(
        """
        SELECT email_address, digest_email_enabled, alert_email_enabled, frequency
        FROM user_notification_settings
        WHERE user_id = %s
        LIMIT 1
        """,
        [user_id],
    )
    if not rows:
        return {
            "email_address": "",
            "digest_email_enabled": False,
            "alert_email_enabled": False,
            "frequency": "daily",
        }
    return _row_to_notification_settings(rows[0])


def upsert_user_notification_settings(
    user_id: int,
    *,
    email_address: str,
    digest_email_enabled: bool,
    alert_email_enabled: bool,
    frequency: str,
) -> dict:
    clean_email = _normalize_email_value(email_address)
    clean_frequency = _normalize_frequency_value(frequency)
    if not clean_email:
        digest_email_enabled = False
        alert_email_enabled = False
    _safe_write(
        """
        INSERT INTO user_notification_settings (
            user_id, email_address, digest_email_enabled,
            alert_email_enabled, frequency, created_at, updated_at
        )
        VALUES (%s, %s, %s, %s, %s, NOW(), NOW())
        ON CONFLICT (user_id) DO UPDATE SET
            email_address = EXCLUDED.email_address,
            digest_email_enabled = EXCLUDED.digest_email_enabled,
            alert_email_enabled = EXCLUDED.alert_email_enabled,
            frequency = EXCLUDED.frequency,
            updated_at = NOW()
        """,
        [
            user_id,
            clean_email,
            digest_email_enabled,
            alert_email_enabled,
            clean_frequency,
        ],
    )
    return get_user_notification_settings(user_id)


def list_alert_email_recipients() -> list[str]:
    rows = _safe_query(
        """
        SELECT email_address
        FROM user_notification_settings
        WHERE alert_email_enabled = TRUE
          AND email_address <> ''
        """
    )
    return [row["email_address"] for row in rows if row.get("email_address")]


def list_digest_email_recipients(frequency: str | None = None) -> list[dict]:
    params = []
    query = """
        SELECT email_address
        FROM user_notification_settings
        WHERE digest_email_enabled = TRUE
          AND email_address <> ''
    """
    if frequency:
        query += " AND frequency = %s"
        params.append(_normalize_frequency_value(frequency))
    rows = _safe_query(
        """
        SELECT email_address, frequency
        FROM user_notification_settings
        WHERE digest_email_enabled = TRUE
          AND email_address <> ''
        """
        + (" AND frequency = %s" if frequency else ""),
        params,
    )
    return [
        {
            "email_address": row["email_address"],
            "frequency": _normalize_frequency_value(row.get("frequency")),
        }
        for row in rows
        if row.get("email_address")
    ]


def change_password(
    user_id: int, new_password: str, *, must_change_password: bool = False
) -> dict:
    rows = _safe_write(
        """
        UPDATE user_account
        SET password_hash = %s,
            must_change_password = %s,
            updated_at = NOW()
        WHERE id = %s
        RETURNING id, username, must_change_password, is_admin, is_active
        """,
        [hash_password(new_password), must_change_password, user_id],
    )
    return _row_to_user(rows[0])


def reset_password(user_id: int, temporary_password: str) -> dict:
    user = change_password(
        user_id,
        temporary_password,
        must_change_password=True,
    )
    delete_other_sessions(user_id)
    return user


def deactivate_user(user_id: int) -> dict | None:
    rows = _safe_write(
        """
        UPDATE user_account
        SET is_active = FALSE,
            updated_at = NOW()
        WHERE id = %s
        RETURNING id, username, must_change_password, is_admin, is_active
        """,
        [user_id],
    )
    delete_other_sessions(user_id)
    return _row_to_user(rows[0]) if rows else None
