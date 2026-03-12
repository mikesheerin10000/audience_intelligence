from __future__ import annotations

import json
from typing import Any

JOB_PROGRESS_PREFIX = "__JOB_PROGRESS__"


def emit_job_progress(
    *,
    stage: str,
    progress_current: int | None = None,
    progress_total: int | None = None,
    message: str | None = None,
    eta_seconds: int | float | None = None,
) -> None:
    payload: dict[str, Any] = {"stage": stage}
    if progress_current is not None:
        payload["progress_current"] = progress_current
    if progress_total is not None:
        payload["progress_total"] = progress_total
    if message is not None:
        payload["message"] = message
    if eta_seconds is not None:
        payload["eta_seconds"] = eta_seconds
    print(f"{JOB_PROGRESS_PREFIX}{json.dumps(payload)}", flush=True)
