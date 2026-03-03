import logging
import time
from datetime import date, datetime, timezone

import requests

from config.settings import KEEPA_API_KEY
from sources.base import BaseSource, DiscoveryResult, MetricResult
from sources.config import already_measured_today, get_source_config

logger = logging.getLogger(__name__)

KEEPA_API = "https://api.keepa.com/product"
KEEPA_EPOCH_OFFSET = 21564000

CSV_SALES_RANK = 3
CSV_RATING = 16
CSV_REVIEW_COUNT = 17


def keepa_minutes_to_date(keepa_min):
    unix_ms = (keepa_min + KEEPA_EPOCH_OFFSET) * 60000
    return datetime.fromtimestamp(unix_ms / 1000, tz=timezone.utc).date()


def parse_interleaved(arr):
    if not arr:
        return []
    pairs = []
    for i in range(0, len(arr) - 1, 2):
        ts = arr[i]
        val = arr[i + 1]
        if val == -1:
            continue
        d = keepa_minutes_to_date(ts)
        pairs.append((d, val))
    return pairs


def fetch_product(asin):
    params = {
        "key": KEEPA_API_KEY,
        "domain": 1,
        "asin": asin,
    }
    resp = requests.get(KEEPA_API, params=params, timeout=30)
    resp.raise_for_status()
    data = resp.json()

    tokens_left = data.get("tokensLeft", "?")
    logger.info("Keepa tokens remaining: %s", tokens_left)

    products = data.get("products", [])
    if not products:
        logger.warning("No Keepa product data for ASIN %s", asin)
        return None
    return products[0]


class KeepaBsrSource(BaseSource):
    def discover(self) -> list[DiscoveryResult]:
        return []

    def measure(
        self, topic_id: int, topic_slug: str, aliases: list[str]
    ) -> list[MetricResult]:
        if not KEEPA_API_KEY:
            logger.debug("KEEPA_API_KEY not set, skipping Keepa")
            return []

        if already_measured_today(topic_id, "kindle"):
            logger.debug(
                "Keepa: already measured today for topic=%s, skipping", topic_slug
            )
            return []

        cfg = get_source_config(topic_id, "keepa")
        if not cfg:
            return []

        asins = cfg.get("asins", {})
        if not asins:
            return []

        today = date.today()
        results = []

        for asin, title in asins.items():
            try:
                product = fetch_product(asin)
            except Exception as e:
                logger.warning("Keepa fetch failed for ASIN %s: %s", asin, e)
                continue
            if not product:
                continue

            csv_data = product.get("csv", [])
            meta = {"asin": asin, "book_title": title, "source_api": "keepa"}

            # Latest BSR
            if len(csv_data) > CSV_SALES_RANK and csv_data[CSV_SALES_RANK]:
                pairs = parse_interleaved(csv_data[CSV_SALES_RANK])
                if pairs:
                    latest_bsr = pairs[-1][1]
                    results.append(
                        MetricResult(
                            source="kindle",
                            topic_id=topic_id,
                            metric_name=f"bsr_{asin}",
                            metric_value=float(latest_bsr),
                            metadata={**meta, "metric_detail": "best_seller_rank"},
                            snapshot_date=today,
                        )
                    )

            # Latest review count
            if len(csv_data) > CSV_REVIEW_COUNT and csv_data[CSV_REVIEW_COUNT]:
                pairs = parse_interleaved(csv_data[CSV_REVIEW_COUNT])
                if pairs:
                    latest_reviews = pairs[-1][1]
                    results.append(
                        MetricResult(
                            source="kindle",
                            topic_id=topic_id,
                            metric_name=f"review_count_{asin}",
                            metric_value=float(latest_reviews),
                            metadata={**meta, "metric_detail": "review_count"},
                            snapshot_date=today,
                        )
                    )

            # Latest rating
            if len(csv_data) > CSV_RATING and csv_data[CSV_RATING]:
                pairs = parse_interleaved(csv_data[CSV_RATING])
                if pairs:
                    latest_rating = pairs[-1][1] / 10.0
                    results.append(
                        MetricResult(
                            source="kindle",
                            topic_id=topic_id,
                            metric_name=f"rating_{asin}",
                            metric_value=latest_rating,
                            metadata={**meta, "metric_detail": "star_rating"},
                            snapshot_date=today,
                        )
                    )

            time.sleep(1)

        if results:
            logger.info(
                "Keepa: topic=%s metrics=%d across %d ASINs",
                topic_slug,
                len(results),
                len(asins),
            )
        return results

    def health_check(self) -> dict:
        if not KEEPA_API_KEY:
            return {
                "source": "keepa",
                "healthy": False,
                "reason": "KEEPA_API_KEY not set",
            }
        try:
            resp = requests.get(
                KEEPA_API,
                params={
                    "key": KEEPA_API_KEY,
                    "domain": 1,
                    "asin": "B0176M3U10",
                },
                timeout=15,
            )
            return {
                "source": "keepa",
                "healthy": resp.status_code == 200,
                "tokens_left": resp.json().get("tokensLeft"),
            }
        except Exception as e:
            return {"source": "keepa", "healthy": False, "error": str(e)}
