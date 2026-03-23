import argparse
import logging
from datetime import datetime

from db.connection import execute_query
from engine.tiktok_book_detector import detect_spiking_books
from engine.tiktok_detector import run_detection

logger = logging.getLogger(__name__)


def _parse_date(s):
    return datetime.strptime(s, "%Y-%m-%d").date()


def main():
    parser = argparse.ArgumentParser(
        description="Detect TikTok hashtag engagement spikes from tiktok_hashtag_daily history."
    )
    parser.add_argument("--all", action="store_true", help="Run for all tracked groups")
    parser.add_argument(
        "--group-id",
        type=int,
        action="append",
        default=[],
        help="Run for a specific group (repeatable)",
    )
    parser.add_argument("--date", type=str, default="", help="As-of date (YYYY-MM-DD)")
    parser.add_argument(
        "--no-corroborate",
        action="store_true",
        help="Skip cross-platform corroboration (faster, but no triage scoring)",
    )
    args = parser.parse_args()

    as_of = _parse_date(args.date) if args.date else None
    do_corroborate = not args.no_corroborate

    if args.all:
        group_ids = None
    elif args.group_id:
        group_ids = args.group_id
    else:
        parser.error("Provide --all or at least one --group-id")
        return

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    if group_ids is None:
        print(
            f"Running TikTok spike detection for all tracked groups | as_of={as_of or 'today'}"
        )
        alerts = run_detection(as_of_date=as_of, corroborate=do_corroborate)
        print(f"Detected {len(alerts)} group spikes total.")
        print("Running book spike detection...")
        book_spikes = detect_spiking_books(as_of_date=as_of, store_alerts=True)
        print(f"Detected {len(book_spikes)} spiking books.")
    else:
        print(
            f"Running TikTok spike detection for {len(group_ids)} group(s) | as_of={as_of or 'today'}"
        )
        for gid in group_ids:
            name_rows = execute_query(
                "SELECT name FROM tiktok_hashtag_group WHERE id = %s", [gid]
            )
            name = name_rows[0]["name"] if name_rows else str(gid)
            print(f"\n== {name} (id={gid}) ==")
            try:
                alerts = run_detection(
                    group_id=gid, as_of_date=as_of, corroborate=do_corroborate
                )
                print(f"Detected {len(alerts)} spikes.")
            except Exception as e:
                print(f"ERROR: detection failed for group_id={gid}: {e}")


if __name__ == "__main__":
    main()
