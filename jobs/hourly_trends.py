import argparse
import logging
import time
from datetime import date, datetime

from sources.google_trends import GoogleTrendsSource
from db.connection import execute_write

logger = logging.getLogger(__name__)


def run_hourly_check():
    start = time.time()
    logger.info("Starting hourly trends check")

    try:
        gt = GoogleTrendsSource()
        health = gt.health_check()
        if not health.get("healthy"):
            logger.warning("Google Trends unhealthy, skipping hourly check: %s", health)
            return

        discoveries = gt.discover()
        breakouts = [d for d in discoveries if d.growth_indicator == "breakout"]

        if breakouts:
            logger.info("Found %d breakout topics in hourly check", len(breakouts))
            for b in breakouts:
                logger.info("BREAKOUT: %s (category=%s)", b.raw_title, b.category_context)

        elapsed = time.time() - start
        logger.info(
            "Hourly check complete in %.1fs: %d discoveries, %d breakouts",
            elapsed, len(discoveries), len(breakouts),
        )
    except Exception:
        logger.exception("Hourly trends check failed")


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    run_hourly_check()
