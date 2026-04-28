from __future__ import annotations

import argparse
import logging
from datetime import date, datetime
from typing import Any

from db.app_config import (
    count_tracked_kindle_rows,
    record_kindle_keepa_success,
    record_nightly_job_success,
)
from engine.bsr_detector import run_detection as run_kindle_detection
from scripts.progress import emit_job_progress
from scripts.scan_kindle_categories import (
    get_tracked_categories,
    run_shared_kindle_scan,
)

logger = logging.getLogger(__name__)


def mark_keepa_success_if_present(
    *, source: str, scan_date: date, metadata: dict[str, Any] | None = None
) -> None:
    tracked_rows = count_tracked_kindle_rows(scan_date)
    if tracked_rows <= 0:
        logger.warning(
            "Keepa scan finished but found 0 tracked kindle_ranking rows for %s",
            scan_date,
        )
        return

    payload = {"tracked_rows_for_date": tracked_rows}
    if metadata:
        payload.update(metadata)
    record_kindle_keepa_success(scan_date=scan_date, source=source, metadata=payload)


def _rows_written(summary: dict[str, Any]) -> int:
    try:
        return int(summary.get("rows_written") or 0)
    except (TypeError, ValueError):
        return 0


def run(*, top_n: int, scan_date: date | None = None) -> dict[str, Any]:
    scan_date = scan_date or date.today()
    categories = get_tracked_categories()
    if not categories:
        raise RuntimeError("No tracked Kindle categories found.")

    scan_summary = run_shared_kindle_scan(
        categories,
        top_n=top_n,
        today_only=True,
        strict_today_only=True,
        force=False,
        print_summary=True,
        progress_sender=emit_job_progress,
    )
    rows_written = _rows_written(scan_summary)
    if rows_written > 0:
        mark_keepa_success_if_present(
            source="jobs.nightly_kindle",
            scan_date=scan_date,
            metadata={
                "categories_scanned": scan_summary.get("categories_scanned"),
                "categories_remaining": scan_summary.get("categories_remaining"),
                "rows_written": rows_written,
            },
        )

    alerts_detected = 0
    if rows_written > 0:
        emit_job_progress(
            stage="Detecting organic spikes",
            progress_current=0,
            progress_total=len(categories),
            message="Running Kindle spike detection after scan",
        )
        for category in categories:
            alerts = run_kindle_detection(
                int(category["id"]),
                as_of_date=scan_date,
                corroborate=False,
            )
            alerts_detected += len(alerts)

    result = {
        "scan_status": scan_summary.get("status"),
        "rows_written": rows_written,
        "categories_remaining": int(scan_summary.get("categories_remaining") or 0),
        "alerts_detected": alerts_detected,
    }
    if rows_written > 0:
        record_nightly_job_success("kindle", target_date=scan_date, result=result)
    logger.info("Nightly Kindle result: %s", result)
    return result


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    parser = argparse.ArgumentParser(
        description="Run production Kindle scan and detection in one process."
    )
    parser.add_argument("--top-n", type=int, default=100)
    parser.add_argument("--date", type=str, default="")
    args = parser.parse_args()

    scan_date = datetime.strptime(args.date, "%Y-%m-%d").date() if args.date else None
    run(top_n=args.top_n, scan_date=scan_date)


if __name__ == "__main__":
    main()
