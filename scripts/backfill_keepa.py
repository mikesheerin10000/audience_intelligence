import json
import logging
import time
from datetime import datetime, timezone

import requests

from config.settings import KEEPA_API_KEY
from db.connection import execute_write
from scripts.common import UPSERT_SQL, run_backfill_main

logger = logging.getLogger(__name__)

KEEPA_API = "https://api.keepa.com/product"
KEEPA_EPOCH_OFFSET = 21564000

# csv indices in Keepa response
CSV_AMAZON_PRICE = 0
CSV_NEW_PRICE = 1
CSV_SALES_RANK = 3
CSV_RATING = 16
CSV_REVIEW_COUNT = 17

TOPIC_ASINS = {
    636: {
        "label": "Heated Rivalry",
        "asins": {
            "B07H5K8SFW": "Heated Rivalry (Kindle, 2019 original)",
            "B07DCTFR2K": "Game Changer (Kindle, Game Changers #1)",
            "B09DW1YSGQ": "The Long Game (Kindle, Game Changers #6)",
        },
    },
    637: {
        "label": "Fourth Wing",
        "asins": {
            "B0BGDM197Q": "Fourth Wing (Kindle)",
        },
    },
    638: {
        "label": "ACOTAR",
        "asins": {
            "B00OZP5VRS": "A Court of Thorns and Roses (Kindle)",
        },
    },
    640: {
        "label": "Daisy Jones",
        "asins": {
            "B07DMZ5YR9": "Daisy Jones & The Six (Kindle)",
        },
    },
    641: {
        "label": "Queen's Gambit",
        "asins": {
            "B07H185G5T": "The Queen's Gambit (Kindle)",
        },
    },
    642: {
        "label": "The Witcher",
        "asins": {
            "B0043M6712": "The Last Wish (Kindle)",
        },
    },
    643: {
        "label": "Salt Fat Acid Heat",
        "asins": {
            "B01HMXV0UQ": "Salt Fat Acid Heat (Kindle)",
        },
    },
    644: {
        "label": "The Home Edit",
        "asins": {
            "B07DZLJF1C": "The Home Edit (Kindle)",
        },
    },
    645: {
        "label": "Virgin River",
        "asins": {
            "B009NEIO6Q": "Virgin River (Kindle)",
        },
    },
    646: {
        "label": "It Ends With Us",
        "asins": {
            "B0176M3U10": "It Ends With Us (Kindle)",
        },
    },
    647: {
        "label": "Bridgerton",
        "asins": {
            "B00UG8RP8Q": "The Duke and I (Kindle)",
        },
    },
}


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


def aggregate_daily(pairs):
    daily = {}
    for d, val in pairs:
        if d not in daily or val < daily[d]:
            daily[d] = val
    return daily


def _resolve_category_names(cat_ids):
    names = {}
    for cid in cat_ids:
        try:
            resp = requests.get(
                "https://api.keepa.com/category",
                params={
                    "key": KEEPA_API_KEY,
                    "domain": 1,
                    "category": cid,
                },
                timeout=15,
            )
            if resp.status_code == 200:
                data = resp.json()
                cat = data.get("categories", {}).get(str(cid), {})
                names[str(cid)] = cat.get("name", f"cat_{cid}")
            else:
                names[str(cid)] = f"cat_{cid}"
            time.sleep(0.3)
        except Exception:
            names[str(cid)] = f"cat_{cid}"
    logger.info("  Resolved %d category names: %s", len(names), names)
    return names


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
    logger.info("  Tokens remaining: %s", tokens_left)

    products = data.get("products", [])
    if not products:
        logger.warning("  No product data returned for ASIN %s", asin)
        return None
    return products[0]


def backfill_asin(topic_id, asin, book_title):
    logger.info("Fetching Keepa data for %s (%s)", asin, book_title)
    product = fetch_product(asin)
    if not product:
        return 0

    csv_data = product.get("csv", [])
    rows_stored = 0
    meta_base = {"asin": asin, "book_title": book_title, "source_api": "keepa"}

    # BSR history (csv[3])
    if len(csv_data) > CSV_SALES_RANK and csv_data[CSV_SALES_RANK]:
        pairs = parse_interleaved(csv_data[CSV_SALES_RANK])
        daily_bsr = aggregate_daily(pairs)
        logger.info(
            "  BSR: %d daily data points (%s to %s)",
            len(daily_bsr),
            min(daily_bsr.keys()) if daily_bsr else "?",
            max(daily_bsr.keys()) if daily_bsr else "?",
        )

        for d in sorted(daily_bsr):
            meta = json.dumps({**meta_base, "metric_detail": "best_seller_rank"})
            execute_write(
                UPSERT_SQL,
                (
                    topic_id,
                    "kindle",
                    f"bsr_{asin}",
                    float(daily_bsr[d]),
                    meta,
                    d,
                ),
            )
            rows_stored += 1

    # Subcategory BSR history (salesRanks)
    sales_ranks = product.get("salesRanks", {})
    if sales_ranks:
        cat_names = _resolve_category_names(list(sales_ranks.keys()))

        for cat_id, arr in sales_ranks.items():
            if str(cat_id) == "133140011":
                continue
            cat_label = cat_names.get(cat_id, f"cat_{cat_id}")
            pairs = parse_interleaved(arr)
            daily = aggregate_daily(pairs)
            if not daily:
                continue
            logger.info(
                "  Subcategory %s (%s): %d daily points", cat_id, cat_label, len(daily)
            )

            for d in sorted(daily):
                meta = json.dumps(
                    {
                        **meta_base,
                        "metric_detail": "subcategory_bsr",
                        "category_id": cat_id,
                        "category_name": cat_label,
                    }
                )
                execute_write(
                    UPSERT_SQL,
                    (
                        topic_id,
                        "kindle",
                        f"bsr_{asin}_cat_{cat_id}",
                        float(daily[d]),
                        meta,
                        d,
                    ),
                )
                rows_stored += 1

    # Review count history (csv[17])
    if len(csv_data) > CSV_REVIEW_COUNT and csv_data[CSV_REVIEW_COUNT]:
        pairs = parse_interleaved(csv_data[CSV_REVIEW_COUNT])
        daily_reviews = aggregate_daily(pairs)
        logger.info("  Reviews: %d data points", len(daily_reviews))

        for d in sorted(daily_reviews):
            meta = json.dumps({**meta_base, "metric_detail": "review_count"})
            execute_write(
                UPSERT_SQL,
                (
                    topic_id,
                    "kindle",
                    f"review_count_{asin}",
                    float(daily_reviews[d]),
                    meta,
                    d,
                ),
            )
            rows_stored += 1

    # Rating history (csv[16])
    if len(csv_data) > CSV_RATING and csv_data[CSV_RATING]:
        pairs = parse_interleaved(csv_data[CSV_RATING])
        daily_rating = aggregate_daily(pairs)
        logger.info("  Ratings: %d data points", len(daily_rating))

        for d in sorted(daily_rating):
            rating_val = daily_rating[d] / 10.0
            meta = json.dumps({**meta_base, "metric_detail": "star_rating"})
            execute_write(
                UPSERT_SQL,
                (
                    topic_id,
                    "kindle",
                    f"rating_{asin}",
                    rating_val,
                    meta,
                    d,
                ),
            )
            rows_stored += 1

    return rows_stored


def backfill_topic(topic_id, cfg, args=None):
    asin_override = getattr(args, "asin", None) if args else None
    if asin_override:
        asins = {asin_override: cfg.get("asins", {}).get(asin_override, asin_override)}
    else:
        asins = cfg["asins"]

    total = 0
    for asin, title in asins.items():
        rows = backfill_asin(topic_id, asin, title)
        print(f"    {title}: {rows} rows stored")
        total += rows
        time.sleep(1)
    return total


def _pre_check(_args):
    if not KEEPA_API_KEY:
        print("KEEPA_API_KEY not set in environment")
        raise SystemExit(1)


def _extra_args(parser):
    parser.add_argument(
        "--asin", type=str, help="Single ASIN to fetch (requires --topic-id)"
    )


if __name__ == "__main__":
    run_backfill_main(
        TOPIC_ASINS,
        backfill_topic,
        "Backfill Amazon BSR/review data via Keepa API",
        pre_check=_pre_check,
        extra_args=_extra_args,
    )
