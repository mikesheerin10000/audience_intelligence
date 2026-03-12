from __future__ import annotations

import json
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
JOB_PROGRESS_PREFIX = "__JOB_PROGRESS__"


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
    def __init__(
        self,
        commands: list[list[str]],
        label: str,
        stage_labels: Optional[list[str]] = None,
    ):
        self.id = uuid.uuid4().hex
        self.commands = commands
        self.label = label
        self.stage_labels = stage_labels or []
        self.lines: list[str] = []
        self.status = "running"
        self.returncode: Optional[int] = None
        self.started_at = time.time()
        self.ended_at: Optional[float] = None
        self.command_index = 0
        self.command_total = len(commands)
        self.stage: Optional[str] = None
        self.progress_current: Optional[int] = None
        self.progress_total: Optional[int] = None
        self.progress_message: Optional[str] = None
        self.eta_seconds: Optional[int] = None
        self._stage_started_at = self.started_at
        self._lock = threading.Lock()
        self._cancelled = False
        self._current_proc: Optional[subprocess.Popen] = None

    def _append(self, line: str):
        with self._lock:
            self.lines.append(line)
            if len(self.lines) > 4000:
                self.lines = self.lines[-4000:]

    @staticmethod
    def _coerce_int(value) -> Optional[int]:
        if value is None:
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    def _set_stage(self, stage: str, message: Optional[str] = None):
        with self._lock:
            self.stage = stage
            self._stage_started_at = time.time()
            if message is not None:
                self.progress_message = message
            self.progress_current = None
            self.progress_total = None
            self.eta_seconds = None

    def _apply_progress_payload(self, payload: dict) -> None:
        current = (
            self._coerce_int(payload.get("progress_current"))
            if "progress_current" in payload
            else None
        )
        total = (
            self._coerce_int(payload.get("progress_total"))
            if "progress_total" in payload
            else None
        )
        eta = (
            self._coerce_int(payload.get("eta_seconds"))
            if "eta_seconds" in payload
            else None
        )

        with self._lock:
            stage = payload.get("stage")
            if isinstance(stage, str) and stage:
                if stage != self.stage:
                    self._stage_started_at = time.time()
                self.stage = stage
            if "progress_current" in payload:
                self.progress_current = current
            if "progress_total" in payload:
                self.progress_total = total
            if "message" in payload:
                msg = payload.get("message")
                self.progress_message = str(msg) if msg is not None else None
            if "eta_seconds" in payload:
                self.eta_seconds = eta
            elif (
                self.progress_current is not None
                and self.progress_total is not None
                and self.progress_current > 0
                and self.progress_total > self.progress_current
            ):
                elapsed = max(0.0, time.time() - self._stage_started_at)
                remaining_units = self.progress_total - self.progress_current
                self.eta_seconds = int(
                    (elapsed / self.progress_current) * remaining_units
                )

    def _consume_progress_line(self, line: str) -> bool:
        if not line.startswith(JOB_PROGRESS_PREFIX):
            return False
        payload_raw = line[len(JOB_PROGRESS_PREFIX) :].strip()
        if not payload_raw:
            return True
        try:
            payload = json.loads(payload_raw)
        except json.JSONDecodeError:
            self._append(f"Invalid progress payload: {payload_raw}")
            return True
        if not isinstance(payload, dict):
            self._append(f"Invalid progress payload shape: {payload_raw}")
            return True
        self._apply_progress_payload(payload)
        return True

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
        self.stage = "Cancelled"
        self.returncode = -15
        self.ended_at = time.time()

    def run(self):
        self._cancelled = False
        try:
            for idx, cmd in enumerate(self.commands, start=1):
                if getattr(self, "_cancelled", False):
                    return
                step_label = f"[{idx}/{len(self.commands)}]"
                stage_label = (
                    self.stage_labels[idx - 1]
                    if idx - 1 < len(self.stage_labels)
                    else f"Step {idx} of {self.command_total}"
                )
                self.command_index = idx
                self._set_stage(
                    stage_label,
                    f"Running command {idx}/{self.command_total}",
                )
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
                        stripped = line.rstrip()
                        if self._consume_progress_line(stripped):
                            continue
                        self._append(stripped)
                proc.wait()
                self._current_proc = None
                if getattr(self, "_cancelled", False):
                    return
                if proc.returncode != 0:
                    self.status = "error"
                    self.stage = f"{stage_label} failed"
                    self.returncode = proc.returncode
                    self.ended_at = time.time()
                    return
            self.status = "complete"
            self.stage = "Complete"
            self.returncode = 0
            self.ended_at = time.time()
        except Exception as exc:  # pragma: no cover
            self._append(f"ERROR: {exc}")
            self.status = "error"
            self.stage = "Error"
            self.returncode = 1
            self.ended_at = time.time()


_jobs: dict[str, Job] = {}
_jobs_lock = threading.Lock()
MAX_CONCURRENT_JOBS = 3
_EVICT_AFTER_SECONDS = 3600


def _evict_old_jobs():
    now = time.time()
    to_remove = [
        jid
        for jid, j in _jobs.items()
        if j.status in ("complete", "error", "cancelled")
        and j.ended_at
        and now - j.ended_at > _EVICT_AFTER_SECONDS
    ]
    for jid in to_remove:
        del _jobs[jid]


def start_job(
    commands: list[list[str]],
    label: str,
    stage_labels: Optional[list[str]] = None,
) -> Job:
    with _jobs_lock:
        _evict_old_jobs()
        running = sum(1 for j in _jobs.values() if j.status == "running")
        if running >= MAX_CONCURRENT_JOBS:
            raise HTTPException(
                status_code=429,
                detail=f"Too many concurrent jobs ({running}/{MAX_CONCURRENT_JOBS}). Wait for a job to finish.",
            )
        job = Job(commands=commands, label=label, stage_labels=stage_labels)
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
    command_index: int
    command_total: int
    stage: Optional[str]
    progress_current: Optional[int]
    progress_total: Optional[int]
    progress_message: Optional[str]
    eta_seconds: Optional[int]


def job_to_response(job: Job, from_line: int = 0) -> JobResponse:
    with job._lock:
        total = len(job.lines)
        lines = job.lines[from_line:]
        command_index = job.command_index
        command_total = job.command_total
        stage = job.stage
        progress_current = job.progress_current
        progress_total = job.progress_total
        progress_message = job.progress_message
        eta_seconds = job.eta_seconds
    return JobResponse(
        id=job.id,
        label=job.label,
        status=job.status,
        returncode=job.returncode,
        started_at=job.started_at,
        ended_at=job.ended_at,
        lines=lines,
        line_count=total,
        command_index=command_index,
        command_total=command_total,
        stage=stage,
        progress_current=progress_current,
        progress_total=progress_total,
        progress_message=progress_message,
        eta_seconds=eta_seconds,
    )


# --- Shared Pydantic models ---


class WatchlistUpdate(BaseModel):
    topic_ids: list[int] = Field(default_factory=list)


class WatchlistStateRequest(BaseModel):
    active: bool
