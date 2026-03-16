from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from api.auth.bootstrap import bootstrap_admin_configured, ensure_bootstrap_admin
from api.auth.dependencies import resolve_current_user
from api.routes import (
    alerts,
    auth,
    backtests,
    config,
    daily_brief,
    dashboard,
    digest,
    instagram,
    interpret,
    kindle,
    operations,
    tiktok,
    topics,
    watchlist,
)

logger = logging.getLogger(__name__)


def _default_auth_required() -> bool:
    configured = os.getenv("APP_AUTH_ENABLED")
    if configured is not None:
        return configured.lower() in ("1", "true", "yes")
    return "pytest" not in sys.modules


_AUTH_REQUIRED = _default_auth_required()
_PUBLIC_API_PATHS = {
    "/api/auth/login",
    "/api/auth/logout",
}

_RATE_LIMIT_RPM = int(os.getenv("RATE_LIMIT_RPM", "120"))
_AUTH_LOGIN_RATE_LIMIT_RPM = int(os.getenv("AUTH_LOGIN_RATE_LIMIT_RPM", "10"))
_TRUST_PROXY_HEADERS = os.getenv("TRUST_PROXY_HEADERS", "").lower() in (
    "1",
    "true",
    "yes",
)
_rate_buckets: dict[str, list[float]] = {}
_RATE_PRUNE_INTERVAL = 300
_rate_last_prune: float = 0.0
_rate_lock = asyncio.Lock()


def _get_client_ip(request: Request) -> str:
    if _TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _rate_limit_for_request(request: Request) -> tuple[str, int]:
    if request.url.path == "/api/auth/login" and _AUTH_LOGIN_RATE_LIMIT_RPM > 0:
        return ("login", _AUTH_LOGIN_RATE_LIMIT_RPM)
    return ("default", _RATE_LIMIT_RPM)


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        global _rate_last_prune
        scope, request_limit = _rate_limit_for_request(request)
        if request_limit <= 0:
            return await call_next(request)
        client_ip = _get_client_ip(request)
        bucket_key = f"{scope}:{client_ip}"
        now = time.monotonic()
        cutoff = now - 60

        async with _rate_lock:
            if now - _rate_last_prune > _RATE_PRUNE_INTERVAL:
                stale = [k for k, v in _rate_buckets.items() if not v or v[-1] < cutoff]
                for k in stale:
                    del _rate_buckets[k]
                _rate_last_prune = now

            window = _rate_buckets.get(bucket_key)
            if window is None:
                window = []
                _rate_buckets[bucket_key] = window
            else:
                _rate_buckets[bucket_key] = window = [t for t in window if t > cutoff]

            if len(window) >= request_limit:
                return Response(
                    status_code=429,
                    content="Rate limit exceeded. Try again shortly.",
                )
            window.append(now)

        return await call_next(request)


class SessionAuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if (
            not _AUTH_REQUIRED
            or request.url.path == "/healthz"
            or not request.url.path.startswith("/api/")
            or request.url.path in _PUBLIC_API_PATHS
        ):
            return await call_next(request)

        user = resolve_current_user(request)
        if user is None:
            return JSONResponse(
                status_code=401,
                content={"detail": "Unauthorized"},
            )

        request.state.current_user = user
        return await call_next(request)


def _bootstrap_admin_on_startup() -> None:
    if not _AUTH_REQUIRED or not bootstrap_admin_configured():
        return
    ensure_bootstrap_admin()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _bootstrap_admin_on_startup()
    yield


app = FastAPI(title="Audience Intelligence API", version="0.2.0", lifespan=lifespan)
app.add_middleware(SessionAuthMiddleware)
app.add_middleware(RateLimitMiddleware)

frontend_origin = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.get("/api/health/sources")
def health_sources():
    from api.helpers import _safe_query

    rows = _safe_query(
        """
        SELECT source,
               MAX(snapshot_date) AS last_date,
               MAX(captured_at) AS last_capture
        FROM signal_snapshot
        GROUP BY source
        ORDER BY source
        """
    )
    sources = {}
    for r in rows:
        sources[r["source"]] = {
            "last_date": str(r["last_date"]) if r.get("last_date") else None,
            "last_capture": str(r["last_capture"]) if r.get("last_capture") else None,
        }

    # Raw ingest freshness can be newer than signal_snapshot for scanner-first sources.
    raw_overrides = {
        "kindle": _safe_query(
            """
            SELECT MAX(kr.snapshot_date) AS last_date,
                   MAX(kr.captured_at) AS last_capture
            FROM kindle_ranking kr
            JOIN kindle_category kc ON kc.id = kr.category_id
            WHERE kc.tracked = TRUE
            """
        ),
        "tiktok": _safe_query(
            """
            SELECT MAX(d.snapshot_date) AS last_date,
                   MAX(d.captured_at) AS last_capture
            FROM tiktok_hashtag_daily d
            JOIN tiktok_hashtag_group g ON g.id = d.group_id
            WHERE g.tracked = TRUE
            """
        ),
        "instagram": _safe_query(
            """
            SELECT MAX(d.snapshot_date) AS last_date,
                   MAX(d.captured_at) AS last_capture
            FROM instagram_hashtag_daily d
            JOIN instagram_hashtag_group g ON g.id = d.group_id
            WHERE g.tracked = TRUE
            """
        ),
    }
    for source, rows in raw_overrides.items():
        row = rows[0] if rows else {}
        if row and row.get("last_date"):
            sources[source] = {
                "last_date": str(row["last_date"]),
                "last_capture": str(row["last_capture"])
                if row.get("last_capture")
                else None,
            }
    return {"status": "ok", "sources": sources}


app.include_router(auth.router)
app.include_router(topics.router)
app.include_router(watchlist.router)
app.include_router(daily_brief.router)
app.include_router(kindle.router)
app.include_router(operations.router)
app.include_router(config.router)
app.include_router(tiktok.router)
app.include_router(instagram.router)
app.include_router(backtests.router)
app.include_router(alerts.router)
app.include_router(dashboard.router)
app.include_router(interpret.router)
app.include_router(digest.router)

_frontend_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"

if _frontend_dist.is_dir():
    app.mount(
        "/assets",
        StaticFiles(directory=_frontend_dist / "assets"),
        name="static-assets",
    )

    @app.get("/{path:path}")
    async def _spa_catch_all(path: str):
        file = (_frontend_dist / path).resolve()
        root = _frontend_dist.resolve()
        if file.is_file() and file.is_relative_to(root):
            return FileResponse(file)
        return FileResponse(_frontend_dist / "index.html")
