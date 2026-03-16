from __future__ import annotations

import os

from api.auth.security import validate_password
from api.auth.service import count_admin_users, create_user


def bootstrap_admin_configured() -> bool:
    return bool(os.getenv("BOOTSTRAP_ADMIN_USERNAME", "").strip()) and bool(
        os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "")
    )


def should_bootstrap_admin(admin_count: int) -> bool:
    return admin_count == 0 and bootstrap_admin_configured()


def ensure_bootstrap_admin() -> None:
    admin_count = count_admin_users()
    if not should_bootstrap_admin(admin_count):
        return
    username = os.getenv("BOOTSTRAP_ADMIN_USERNAME", "").strip()
    password = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "")
    try:
        validate_password(password)
    except ValueError as exc:
        raise RuntimeError(
            "BOOTSTRAP_ADMIN_PASSWORD must be at least 8 characters long"
        ) from exc
    create_user(
        username,
        password,
        is_admin=True,
        must_change_password=True,
    )
