from __future__ import annotations

import logging
import sys

from fastapi import HTTPException
from pydantic import BaseModel, Field

from db.connection import execute_query, execute_write, get_cursor

PYTHON = sys.executable

logger = logging.getLogger(__name__)


def escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _safe_query(sql: str, params=None):
    try:
        return execute_query(sql, params)
    except Exception as exc:
        logger.exception("Database query failed: %s", exc)
        raise HTTPException(
            status_code=500, detail="An internal error occurred."
        ) from exc


def _safe_write(sql: str, params=None):
    try:
        return execute_write(sql, params)
    except Exception as exc:
        logger.exception("Database write failed: %s", exc)
        raise HTTPException(
            status_code=500, detail="An internal error occurred."
        ) from exc


def _safe_transaction(writes: list[tuple[str, list | None]]):
    try:
        with get_cursor(commit=True) as cur:
            for sql, params in writes:
                cur.execute(sql, params)
    except Exception as exc:
        logger.exception("Database transaction failed: %s", exc)
        raise HTTPException(
            status_code=500, detail="An internal error occurred."
        ) from exc


# --- Shared Pydantic models ---


class WatchlistUpdate(BaseModel):
    topic_ids: list[int] = Field(default_factory=list)


class WatchlistStateRequest(BaseModel):
    active: bool
