import argparse
import json
import logging
from datetime import date, datetime

from db.connection import execute_query
from engine.bsr_detector import run_detection

logger = logging.getLogger(__name__)
JOB_PROGRESS_PREFIX = "__JOB_PROGRESS__"


def emit_job_progress(
    *,
    stage: str,
    progress_current: int | None = None,
    progress_total: int | None = None,
    message: str | None = None,
    eta_seconds: int | None = None,
) -> None:
    payload: dict[str, object] = {"stage": stage}
    if progress_current is not None:
        payload["progress_current"] = progress_current
    if progress_total is not None:
        payload["progress_total"] = progress_total
    if message is not None:
        payload["message"] = message
    if eta_seconds is not None:
        payload["eta_seconds"] = eta_seconds
    print(f"{JOB_PROGRESS_PREFIX}{json.dumps(payload)}", flush=True)


def _parse_date(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def get_tracked_categories():
    return execute_query(
        "SELECT id, category_name FROM kindle_category WHERE tracked = TRUE ORDER BY category_name"
    )


def main():
    parser = argparse.ArgumentParser(
        description="Detect Kindle BSR spikes from existing kindle_ranking history and store discovery_alert rows."
    )
    parser.add_argument(
        "--all", action="store_true", help="Run for all tracked categories"
    )
    parser.add_argument(
        "--category-id",
        type=int,
        action="append",
        default=[],
        help="Run for a specific kindle_category.id (repeatable)",
    )
    parser.add_argument("--date", type=str, default="", help="As-of date (YYYY-MM-DD)")
    parser.add_argument(
        "--no-corroborate",
        action="store_true",
        help="Skip external corroboration calls",
    )
    args = parser.parse_args()

    as_of = _parse_date(args.date) if args.date else None
    corroborate = not args.no_corroborate

    if args.all:
        cats = get_tracked_categories()
        category_ids = [int(c["id"]) for c in cats]
        if not category_ids:
            print("No tracked categories found.")
            raise SystemExit(1)
    else:
        category_ids = [int(x) for x in (args.category_id or [])]
        if not category_ids:
            parser.error("Provide --all or at least one --category-id")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    print(
        f"Running spike detection for {len(category_ids)} category(ies) "
        f"| corroborate={corroborate} | as_of={as_of or 'today'}"
    )
    total_categories = len(category_ids)
    emit_job_progress(
        stage="Detecting organic spikes",
        progress_current=0,
        progress_total=total_categories,
        message=f"Starting spike detection for {total_categories} categories",
    )
    for idx, cid in enumerate(category_ids, start=1):
        name_rows = execute_query(
            "SELECT category_name FROM kindle_category WHERE id = %s", [cid]
        )
        name = name_rows[0]["category_name"] if name_rows else str(cid)
        emit_job_progress(
            stage="Detecting organic spikes",
            progress_current=idx - 1,
            progress_total=total_categories,
            message=f"Detecting spikes in {name}",
        )
        print(f"\n== {name} (id={cid}) ==")
        try:
            alerts = run_detection(cid, as_of_date=as_of, corroborate=corroborate)
            print(f"Detected {len(alerts)} spikes.")
        except Exception as e:
            print(f"ERROR: detection failed for category_id={cid}: {e}")
        finally:
            emit_job_progress(
                stage="Detecting organic spikes",
                progress_current=idx,
                progress_total=total_categories,
                message=f"Finished {name}",
            )


if __name__ == "__main__":
    main()
