from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
import uuid
from typing import Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field

from db.connection import execute_query, execute_write, get_cursor

PYTHON = sys.executable

logger = logging.getLogger(__name__)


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


# --- Job runner ---


class Job:
    def __init__(self, commands: list[list[str]], label: str):
        self.id = uuid.uuid4().hex
        self.commands = commands
        self.label = label
        self.lines: list[str] = []
        self.status = "running"
        self.returncode: Optional[int] = None
        self.started_at = time.time()
        self.ended_at: Optional[float] = None
        self._lock = threading.Lock()
        self._cancelled = False
        self._current_proc: Optional[subprocess.Popen] = None

    def _append(self, line: str):
        with self._lock:
            self.lines.append(line)
            if len(self.lines) > 4000:
                self.lines = self.lines[-4000:]

    def cancel(self):
        with self._lock:
            if self.status != "running":
                return
            self._cancelled = True
            proc = getattr(self, "_current_proc", None)
        if proc is not None:
            try:
                proc.terminate()
            except OSError:
                pass
        self._append("Cancelled by user.")
        self.status = "cancelled"
        self.returncode = -15
        self.ended_at = time.time()

    def run(self):
        self._cancelled = False
        try:
            for idx, cmd in enumerate(self.commands, start=1):
                if getattr(self, "_cancelled", False):
                    return
                step_label = f"[{idx}/{len(self.commands)}]"
                self._append(f"{step_label} $ {' '.join(cmd)}")
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                self._current_proc = proc
                if proc.stdout is not None:
                    for line in proc.stdout:
                        self._append(line.rstrip())
                proc.wait()
                self._current_proc = None
                if getattr(self, "_cancelled", False):
                    return
                if proc.returncode != 0:
                    self.status = "error"
                    self.returncode = proc.returncode
                    self.ended_at = time.time()
                    return
            self.status = "complete"
            self.returncode = 0
            self.ended_at = time.time()
        except Exception as exc:  # pragma: no cover
            self._append(f"ERROR: {exc}")
            self.status = "error"
            self.returncode = 1
            self.ended_at = time.time()


_jobs: dict[str, Job] = {}
_jobs_lock = threading.Lock()


def start_job(commands: list[list[str]], label: str) -> Job:
    job = Job(commands=commands, label=label)
    with _jobs_lock:
        _jobs[job.id] = job
    thread = threading.Thread(target=job.run, daemon=True)
    thread.start()
    return job


def get_job(job_id: str) -> Job:
    with _jobs_lock:
        job = _jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


class JobResponse(BaseModel):
    id: str
    label: str
    status: str
    returncode: Optional[int]
    started_at: float
    ended_at: Optional[float]
    lines: list[str]
    line_count: int


def job_to_response(job: Job, from_line: int = 0) -> JobResponse:
    with job._lock:
        total = len(job.lines)
        lines = job.lines[from_line:]
    return JobResponse(
        id=job.id,
        label=job.label,
        status=job.status,
        returncode=job.returncode,
        started_at=job.started_at,
        ended_at=job.ended_at,
        lines=lines,
        line_count=total,
    )


# --- Shared Pydantic models ---


class WatchlistUpdate(BaseModel):
    topic_ids: list[int] = Field(default_factory=list)


class WatchlistStateRequest(BaseModel):
    active: bool
