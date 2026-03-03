import argparse
import json
import logging
from datetime import date, timedelta

from db.connection import execute_query, execute_write
from engine.cross_platform import compute_composite_score, save_scores

logger = logging.getLogger(__name__)

UPSERT_SQL = """
    INSERT INTO signal_snapshot
        (topic_id, source, metric_name, metric_value, metadata, snapshot_date)
    VALUES (%s, %s, %s, %s, %s::jsonb, %s)
    ON CONFLICT (topic_id, source, metric_name, snapshot_date)
    DO UPDATE SET
        metric_value = EXCLUDED.metric_value,
        metadata     = EXCLUDED.metadata,
        captured_at  = NOW()
"""


def backfill_from_pytrends(topic_id: int, keywords: list[str]):
    from pytrends.request import TrendReq

    pytrends = TrendReq(hl="en-US", tz=360)
    pytrends.build_payload(keywords[:5], timeframe="today 3-m", geo="US")
    df = pytrends.interest_over_time()

    if df is None or df.empty:
        logger.error("No data returned from pytrends")
        return 0

    primary_col = keywords[0]
    if primary_col not in df.columns:
        for col in df.columns:
            if col != "isPartial":
                primary_col = col
                break

    if primary_col not in df.columns:
        logger.error("Column '%s' not found in response", primary_col)
        return 0

    series = df[primary_col]
    count = 0

    for ts, value in series.items():
        snapshot_date = ts.date()
        interest_val = float(value)

        execute_write(
            UPSERT_SQL,
            (
                topic_id,
                "google_trends",
                "interest_over_time",
                interest_val,
                json.dumps(
                    {
                        "keyword": primary_col,
                        "timeframe": "today 3-m",
                        "backfilled": True,
                    }
                ),
                snapshot_date,
            ),
        )

        idx = series.index.get_loc(ts)
        start_idx = max(0, idx - 6)
        window = series.iloc[start_idx : idx + 1]
        avg_7d = float(window.mean())

        execute_write(
            UPSERT_SQL,
            (
                topic_id,
                "google_trends",
                "interest_7d_avg",
                avg_7d,
                json.dumps({"keyword": primary_col, "window": 7, "backfilled": True}),
                snapshot_date,
            ),
        )
        count += 1

    logger.info("Stored %d days of GT interest data for topic_id=%d", count, topic_id)
    return count


def rescore_topic(topic_id: int, start_date: date, end_date: date):
    current = start_date
    scored = 0
    while current <= end_date:
        try:
            score = compute_composite_score(topic_id, current)
            save_scores([score], current)
            scored += 1
        except Exception:
            logger.exception("Failed to score topic_id=%d on %s", topic_id, current)
        current += timedelta(days=1)
    logger.info("Re-scored %d days for topic_id=%d", scored, topic_id)
    return scored


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Backfill Google Trends data from pytrends time series"
    )
    parser.add_argument(
        "--topic-id", type=int, required=True, help="Topic ID to backfill"
    )
    parser.add_argument(
        "--keywords", nargs="+", required=True, help="Keywords to search"
    )
    parser.add_argument(
        "--rescore", action="store_true", help="Re-score all dates after backfill"
    )
    args = parser.parse_args()

    days_stored = backfill_from_pytrends(args.topic_id, args.keywords)

    if days_stored > 0 and args.rescore:
        rows = execute_query(
            "SELECT MIN(snapshot_date) as min_d, MAX(snapshot_date) as max_d "
            "FROM signal_snapshot WHERE topic_id = %s AND source = 'google_trends'",
            (args.topic_id,),
        )
        if rows and rows[0]["min_d"]:
            rescore_topic(args.topic_id, rows[0]["min_d"], rows[0]["max_d"])

    print(f"Done. Stored {days_stored} days of GT data.")
