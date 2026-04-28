from __future__ import annotations

import argparse
import json
import logging
import os
import urllib.request
from datetime import datetime, timezone
from typing import Any

from config import settings
from db.app_config import get_json_config, nightly_job_success_key

logger = logging.getLogger(__name__)

MONITORED_JOBS = ("kindle", "tiktok", "refresh")


def _parse_utc_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    normalized = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _alert(job: str, reason: str, message: str) -> dict[str, str]:
    return {
        "job": job,
        "severity": "high",
        "reason": reason,
        "message": message,
    }


def check_nightly_freshness(
    *,
    max_age_hours: int,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    jobs: dict[str, Any] = {}
    alerts: list[dict[str, str]] = []

    for job in MONITORED_JOBS:
        payload = get_json_config(nightly_job_success_key(job))
        if not payload:
            jobs[job] = {"status": "missing"}
            alerts.append(
                _alert(job, "missing_success_marker", f"{job} has no success marker")
            )
            continue

        last_success_at = _parse_utc_timestamp(payload.get("last_success_at"))
        if last_success_at is None:
            jobs[job] = {"status": "invalid", "payload": payload}
            alerts.append(
                _alert(
                    job,
                    "invalid_success_marker",
                    f"{job} has an invalid last_success_at marker",
                )
            )
            continue

        age_hours = round((now - last_success_at).total_seconds() / 3600, 1)
        jobs[job] = {
            "status": "ok" if age_hours <= max_age_hours else "stale",
            "last_success_at": last_success_at.isoformat().replace("+00:00", "Z"),
            "target_date": payload.get("target_date"),
            "age_hours": age_hours,
            "result": payload.get("result") or {},
        }
        if age_hours > max_age_hours:
            alerts.append(
                _alert(
                    job,
                    "stale_success_marker",
                    f"{job} last succeeded {age_hours}h ago, "
                    f"over the {max_age_hours}h limit",
                )
            )

    return {
        "status": "alert" if alerts else "ok",
        "checked_at": now.isoformat().replace("+00:00", "Z"),
        "max_age_hours": max_age_hours,
        "jobs": jobs,
        "alerts": alerts,
    }


def _slack_text(payload: dict[str, Any]) -> str:
    if payload.get("status") == "ok":
        return "Nightly monitor OK: all job success markers are fresh."
    lines = ["Nightly monitor ALERT"]
    for alert in payload.get("alerts", []):
        lines.append(f"- {alert.get('message')}")
    return "\n".join(lines)


def post_slack_alert(webhook_url: str, payload: dict[str, Any]) -> bool:
    body = json.dumps({"text": _slack_text(payload)}).encode("utf-8")
    request = urllib.request.Request(
        webhook_url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return 200 <= response.status < 300


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    parser = argparse.ArgumentParser(
        description="Check production nightly job freshness markers."
    )
    parser.add_argument(
        "--max-age-hours",
        type=int,
        default=int(os.getenv("NIGHTLY_MONITOR_MAX_AGE_HOURS", "30")),
    )
    parser.add_argument(
        "--slack-webhook-url",
        default=os.getenv("NIGHTLY_MONITOR_SLACK_WEBHOOK_URL")
        or settings.SLACK_WEBHOOK_URL,
    )
    args = parser.parse_args(argv)

    payload = check_nightly_freshness(max_age_hours=args.max_age_hours)
    print(json.dumps(payload, indent=2, sort_keys=True))

    if payload["status"] != "ok":
        if args.slack_webhook_url:
            post_slack_alert(args.slack_webhook_url, payload)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
