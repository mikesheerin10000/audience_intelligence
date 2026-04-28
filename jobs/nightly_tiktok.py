from __future__ import annotations

import argparse
import logging
import time
from datetime import date, datetime
from typing import Any

from db.app_config import record_nightly_job_success
from engine.tiktok_book_detector import detect_spiking_books
from engine.tiktok_detector import run_detection as run_group_detection
from scripts.scan_tiktok_hashtags import (
    get_tracked_groups_full,
    scan_group,
    scan_keywords,
)

logger = logging.getLogger(__name__)


def run(*, scan_date: date | None = None) -> dict[str, Any]:
    scan_date = scan_date or date.today()
    groups = get_tracked_groups_full()
    if not groups:
        raise RuntimeError("No tracked TikTok groups found.")

    rows_written = 0
    for group in groups:
        logger.info("Scanning TikTok group: %s", group.get("name") or group.get("id"))
        rows_written += int(scan_group(group) or 0)
        time.sleep(2)

    for group in groups:
        scan_keywords(group)
        time.sleep(1)

    group_alerts = run_group_detection(as_of_date=scan_date)
    book_alerts = detect_spiking_books(as_of_date=scan_date, store_alerts=True)

    result = {
        "groups_scanned": len(groups),
        "rows_written": rows_written,
        "group_alerts_detected": len(group_alerts),
        "book_alerts_detected": len(book_alerts),
    }
    record_nightly_job_success("tiktok", target_date=scan_date, result=result)
    logger.info("Nightly TikTok result: %s", result)
    return result


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    parser = argparse.ArgumentParser(
        description="Run production TikTok scan and detection in one process."
    )
    parser.add_argument("--date", type=str, default="")
    args = parser.parse_args()

    scan_date = datetime.strptime(args.date, "%Y-%m-%d").date() if args.date else None
    run(scan_date=scan_date)


if __name__ == "__main__":
    main()
