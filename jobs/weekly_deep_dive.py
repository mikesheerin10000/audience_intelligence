import argparse
import logging
import time
from datetime import date, datetime

from db.connection import execute_query
from engine.fandom_profiler import generate_profile, auto_profile_top_topics

logger = logging.getLogger(__name__)


def run_weekly_deep_dive(min_score=60):
    start = time.time()
    logger.info("Starting weekly deep dive (min_score=%d)", min_score)

    try:
        profiles_generated = auto_profile_top_topics(min_score=min_score)
        elapsed = time.time() - start
        logger.info(
            "Weekly deep dive complete in %.1fs: %d profiles generated",
            elapsed, profiles_generated,
        )
    except Exception:
        logger.exception("Weekly deep dive failed")


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = argparse.ArgumentParser(description="Run weekly fandom profile deep dive")
    parser.add_argument(
        "--min-score", type=int, default=60,
        help="Minimum composite score to trigger profile generation",
    )
    args = parser.parse_args()
    run_weekly_deep_dive(min_score=args.min_score)
