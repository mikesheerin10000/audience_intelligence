from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from api.auth.dependencies import require_admin_user, require_current_user
from api.auth.security import validate_password, verify_password
from api.auth.service import (
    change_password,
    create_session,
    create_user,
    deactivate_user,
    delete_other_sessions,
    delete_session_by_token,
    get_user_auth_record,
    get_user_by_username,
    list_users,
    reset_password,
    touch_last_login,
)
from config.settings import (
    AUTH_COOKIE_SECURE,
    AUTH_SESSION_COOKIE_NAME,
    AUTH_SESSION_TTL_HOURS,
)

router = APIRouter()

_COOKIE_MAX_AGE = AUTH_SESSION_TTL_HOURS * 60 * 60


class LoginRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


class CreateUserRequest(BaseModel):
    username: str
    temporary_password: str
    is_admin: bool = False


class ResetPasswordRequest(BaseModel):
    temporary_password: str


def _serialize_user(user: dict) -> dict:
    return {
        "id": user["id"],
        "username": user["username"],
        "must_change_password": user["must_change_password"],
        "is_admin": user["is_admin"],
        "is_active": user["is_active"],
    }


def _set_session_cookie(response: JSONResponse, token: str) -> None:
    response.set_cookie(
        AUTH_SESSION_COOKIE_NAME,
        token,
        httponly=True,
        samesite="lax",
        secure=AUTH_COOKIE_SECURE,
        max_age=_COOKIE_MAX_AGE,
        path="/",
    )


def _clear_session_cookie(response: JSONResponse) -> None:
    response.delete_cookie(
        AUTH_SESSION_COOKIE_NAME,
        httponly=True,
        samesite="lax",
        secure=AUTH_COOKIE_SECURE,
        path="/",
    )


def _require_reasonable_password(password: str) -> str:
    try:
        return validate_password(password)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc


@router.post("/api/auth/login")
def login(payload: LoginRequest, request: Request):
    user = get_user_by_username(payload.username)
    if (
        user is None
        or not user["is_active"]
        or not verify_password(payload.password, user["password_hash"])
    ):
        raise HTTPException(status_code=401, detail="Invalid username or password")

    token = create_session(
        user_id=int(user["id"]),
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("User-Agent"),
    )
    touch_last_login(int(user["id"]))
    response = JSONResponse({"user": _serialize_user(user)})
    _set_session_cookie(response, token)
    return response


@router.post("/api/auth/logout")
def logout(request: Request):
    token = request.cookies.get(AUTH_SESSION_COOKIE_NAME)
    delete_session_by_token(token)
    response = JSONResponse({"ok": True})
    _clear_session_cookie(response)
    return response


@router.get("/api/auth/me")
def auth_me(request: Request):
    user = require_current_user(request)
    return {"user": _serialize_user(user)}


@router.post("/api/auth/change-password")
def auth_change_password(payload: ChangePasswordRequest, request: Request):
    current_user = require_current_user(request)
    auth_record = get_user_auth_record(int(current_user["id"]))
    if auth_record is None or not verify_password(
        payload.current_password, auth_record["password_hash"]
    ):
        raise HTTPException(status_code=401, detail="Current password is incorrect")

    if verify_password(payload.new_password, auth_record["password_hash"]):
        raise HTTPException(
            status_code=422,
            detail="New password must be different from your current password",
        )

    new_password = _require_reasonable_password(payload.new_password)
    updated_user = change_password(
        int(current_user["id"]),
        new_password,
        must_change_password=False,
    )
    keep_token = request.cookies.get(AUTH_SESSION_COOKIE_NAME)
    delete_other_sessions(int(current_user["id"]), keep_token=keep_token)
    return {"user": _serialize_user(updated_user)}


@router.get("/api/auth/users")
def auth_list_users(request: Request):
    require_admin_user(request)
    return {"items": list_users()}


@router.post("/api/auth/users")
def auth_create_user(payload: CreateUserRequest, request: Request):
    require_admin_user(request)
    password = _require_reasonable_password(payload.temporary_password)
    user = create_user(
        payload.username,
        password,
        is_admin=payload.is_admin,
        must_change_password=True,
    )
    return {"user": _serialize_user(user)}


@router.post("/api/auth/users/{user_id}/reset-password")
def auth_reset_password(user_id: int, payload: ResetPasswordRequest, request: Request):
    require_admin_user(request)
    password = _require_reasonable_password(payload.temporary_password)
    user = reset_password(user_id, password)
    return {"user": _serialize_user(user)}


@router.post("/api/auth/users/{user_id}/deactivate")
def auth_deactivate_user(user_id: int, request: Request):
    current_user = require_admin_user(request)
    if int(current_user["id"]) == user_id:
        raise HTTPException(status_code=400, detail="You cannot deactivate yourself")
    user = deactivate_user(user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return {"user": _serialize_user(user)}
