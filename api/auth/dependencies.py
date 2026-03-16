from __future__ import annotations

from fastapi import HTTPException, Request

from api.auth.service import get_user_by_session_token
from config.settings import AUTH_SESSION_COOKIE_NAME


def resolve_current_user(request: Request) -> dict | None:
    token = request.cookies.get(AUTH_SESSION_COOKIE_NAME)
    return get_user_by_session_token(token)


def current_user_or_none(request: Request) -> dict | None:
    return getattr(request.state, "current_user", None)


def require_current_user(request: Request) -> dict:
    user = current_user_or_none(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Unauthorized")
    return user


def require_admin_user(request: Request) -> dict:
    user = require_current_user(request)
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="Forbidden")
    return user
