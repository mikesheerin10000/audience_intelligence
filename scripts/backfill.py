import argparse
import logging
from datetime import date, timedelta

from jobs.daily_discovery import run_daily_pipeline

logger = logging.getLogger(__name__)


def backfill(start_date, end_date):
    current = start_date
    while current <= end_date:
        logger.info("Backfilling for %s", current)
        try:
            results = run_daily_pipeline(target_date=current)
            logger.info("Backfill %s results: %s", current, results)
        except Exception:
            logger.exception("Backfill failed for %s", current)
        current += timedelta(days=1)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = argparse.ArgumentParser(description="Backfill historical data")
    parser.add_argument(
        "--start", type=str, required=True, help="Start date YYYY-MM-DD"
    )
    parser.add_argument(
        "--end", type=str, default=None, help="End date YYYY-MM-DD (default: today)"
    )
    args = parser.parse_args()

    from datetime import datetime

    start = datetime.strptime(args.start, "%Y-%m-%d").date()
    end = datetime.strptime(args.end, "%Y-%m-%d").date() if args.end else date.today()

    backfill(start, end)
