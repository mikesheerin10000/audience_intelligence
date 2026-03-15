from __future__ import annotations

import os

from api.auth.service import count_admin_users, create_user


def should_bootstrap_admin(admin_count: int) -> bool:
    return (
        admin_count == 0
        and bool(os.getenv("BOOTSTRAP_ADMIN_USERNAME", "").strip())
        and bool(os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "").strip())
    )


def ensure_bootstrap_admin() -> None:
    admin_count = count_admin_users()
    if not should_bootstrap_admin(admin_count):
        return
    create_user(
        os.getenv("BOOTSTRAP_ADMIN_USERNAME", "").strip(),
        os.getenv("BOOTSTRAP_ADMIN_PASSWORD", ""),
        is_admin=True,
        must_change_password=True,
    )
