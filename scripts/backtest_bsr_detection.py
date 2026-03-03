import argparse
import logging
import time
from datetime import date, timedelta

from db.connection import execute_query
from engine.bsr_detector import detect_bsr_spikes_all_subcategories
from scripts.scan_kindle_categories import (
    extract_current_price,
    fetch_best_sellers,
    fetch_products_batch,
    insert_ranking,
    store_bsr_history,
    upsert_book,
)

logger = logging.getLogger(__name__)

KNOWN_ADAPTATIONS = {
    "B00OZP5VRS": {"title": "ACOTAR", "adaptation_date": "2021-03-01"},
    "B0BGDM197Q": {"title": "Fourth Wing", "adaptation_date": "2023-10-15"},
    "B07H5K8SFW": {"title": "Heated Rivalry", "adaptation_date": "2025-11-28"},
    "B07DMZ5YR9": {"title": "Daisy Jones", "adaptation_date": "2023-03-03"},
    "B07H185G5T": {"title": "Queen's Gambit", "adaptation_date": "2020-10-23"},
    "B0043M6712": {"title": "The Witcher", "adaptation_date": "2019-12-20"},
    "B009NEIO6Q": {"title": "Virgin River", "adaptation_date": "2019-12-06"},
    "B0176M3U10": {"title": "It Ends With Us", "adaptation_date": "2024-08-09"},
    "B00UG8RP8Q": {"title": "Bridgerton", "adaptation_date": "2020-12-25"},
}


def ingest_category_books(category_db_id, node_id, top_n=50):
    logger.info("Fetching current best sellers for node %s (top %d)", node_id, top_n)
    asins = fetch_best_sellers(node_id)
    if not asins:
        logger.warning("No best sellers returned")
        return []

    asins = asins[:top_n]
    today = date.today()
    ingested = []

    batch_size = 20
    for i in range(0, len(asins), batch_size):
        batch = asins[i : i + batch_size]
        logger.info("Fetching product batch %d-%d", i + 1, i + len(batch))
        try:
            products = fetch_products_batch(batch)
        except Exception as e:
            logger.error("Failed to fetch batch: %s", e)
            time.sleep(2)
            continue

        for rank_pos, product in enumerate(products, start=i + 1):
            asin = product.get("asin", "")
            price = extract_current_price(product)
            book_id = upsert_book(product, price)
            if book_id is None:
                continue

            from scripts.backfill_keepa import CSV_SALES_RANK, parse_interleaved

            csv_data = product.get("csv", [])
            bsr = None
            if len(csv_data) > CSV_SALES_RANK and csv_data[CSV_SALES_RANK]:
                pairs = parse_interleaved(csv_data[CSV_SALES_RANK])
                if pairs:
                    _, bsr = pairs[-1]

            insert_ranking(book_id, category_db_id, rank_pos, bsr, price, today)
            history_rows = store_bsr_history(product, book_id, category_db_id)

            ingested.append(
                {
                    "asin": asin,
                    "book_id": book_id,
                    "title": product.get("title", "Unknown"),
                    "author": product.get("author", ""),
                    "history_rows": history_rows,
                }
            )
            logger.info(
                "  #%d %s: %d history rows",
                rank_pos,
                product.get("title", "?")[:50],
                history_rows,
            )

        time.sleep(1)

    return ingested


def run_backtest(category_id, start_date=None, end_date=None, step_days=7):
    if end_date is None:
        end_date = date.today()
    if start_date is None:
        start_date = end_date - timedelta(days=365 * 3)

    logger.info(
        "Running backtest for category %s from %s to %s (step=%dd)",
        category_id,
        start_date,
        end_date,
        step_days,
    )

    all_detections = {}
    current = start_date
    while current <= end_date:
        alerts = detect_bsr_spikes_all_subcategories(category_id, as_of_date=current)
        for alert in alerts:
            asin = alert["asin"]
            if asin not in all_detections:
                all_detections[asin] = {
                    "title": alert["title"],
                    "author": alert["author"],
                    "first_detected": current,
                    "detections": [],
                }
            all_detections[asin]["detections"].append(
                {
                    "date": current,
                    "category": alert.get("category_name", "?"),
                    "bsr_current": alert["bsr_current"],
                    "bsr_improvement": alert["bsr_improvement"],
                    "spike_type": alert["spike_type"],
                    "spiking_categories": [
                        c["category"] for c in alert.get("spiking_categories", [])
                    ],
                }
            )
        current += timedelta(days=step_days)

    return all_detections


def print_results(detections):
    if not detections:
        print("\nNo BSR spikes detected in backtest period.")
        return

    print(f"\n{'=' * 80}")
    print(f"BACKTEST RESULTS: {len(detections)} books with detected BSR spikes")
    print(f"{'=' * 80}")

    for asin, info in sorted(detections.items(), key=lambda x: x[1]["first_detected"]):
        title = info["title"]
        author = info["author"]
        first = info["first_detected"]
        count = len(info["detections"])

        known = KNOWN_ADAPTATIONS.get(asin)
        adaptation_note = ""
        if known:
            adapt_date = date.fromisoformat(known["adaptation_date"])
            days_before = (adapt_date - first).days
            if days_before > 0:
                adaptation_note = f" ** DETECTED {days_before}d BEFORE adaptation ({known['adaptation_date']}) **"
            else:
                adaptation_note = f" (adaptation was {abs(days_before)}d earlier)"

        organic_count = sum(
            1 for d in info["detections"] if d["spike_type"] == "organic"
        )
        promo_count = count - organic_count

        print(f"\n  {title} by {author} [{asin}]")
        print(
            f"    First detected: {first} ({count} detections: {organic_count} organic, {promo_count} promo)"
        )
        if adaptation_note:
            print(f"    {adaptation_note}")

        best = min(info["detections"], key=lambda d: d["bsr_current"])
        print(
            f"    Best BSR seen: #{best['bsr_current']:,} on {best['date']} "
            f"(improvement: {best['bsr_improvement']:.0%})"
        )

        all_cats = set()
        for d in info["detections"]:
            for c in d.get("spiking_categories", []):
                all_cats.add(c)
        if all_cats:
            print(f"    Spiking in: {', '.join(sorted(all_cats))}")

    # Summary for known adaptations
    print(f"\n{'=' * 80}")
    print("KNOWN ADAPTATION COMPARISON")
    print(f"{'=' * 80}")
    for asin, known in KNOWN_ADAPTATIONS.items():
        detected = detections.get(asin)
        if detected:
            adapt_date = date.fromisoformat(known["adaptation_date"])
            days_before = (adapt_date - detected["first_detected"]).days
            status = (
                f"DETECTED {days_before}d before"
                if days_before > 0
                else f"detected {abs(days_before)}d after"
            )
            print(
                f"  {known['title']}: {status} (first spike: {detected['first_detected']})"
            )
        else:
            print(f"  {known['title']}: NOT DETECTED in category scan")


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = argparse.ArgumentParser(description="Backtest BSR spike detection")
    parser.add_argument(
        "--category-id", type=int, required=True, help="kindle_category.id to backtest"
    )
    parser.add_argument(
        "--top-n",
        type=int,
        default=50,
        help="Number of top books to ingest (default 50)",
    )
    parser.add_argument(
        "--start-date", type=str, help="Start date for backtest (YYYY-MM-DD)"
    )
    parser.add_argument(
        "--end-date", type=str, help="End date for backtest (YYYY-MM-DD)"
    )
    parser.add_argument(
        "--step-days",
        type=int,
        default=7,
        help="Days between detection runs (default 7)",
    )
    parser.add_argument(
        "--skip-ingest",
        action="store_true",
        help="Skip ingesting books (use existing data)",
    )
    args = parser.parse_args()

    from config.settings import KEEPA_API_KEY

    if not KEEPA_API_KEY and not args.skip_ingest:
        print("KEEPA_API_KEY not set in environment")
        raise SystemExit(1)

    cat = execute_query(
        "SELECT id, amazon_node_id, category_name FROM kindle_category WHERE id = %s",
        [args.category_id],
    )
    if not cat:
        print(f"Category ID {args.category_id} not found")
        raise SystemExit(1)
    cat = cat[0]
    print(
        f"Backtesting category: {cat['category_name']} (node {cat['amazon_node_id']})"
    )

    if not args.skip_ingest:
        print(f"\nStep 1: Ingesting top {args.top_n} books with full BSR history...")
        ingested = ingest_category_books(cat["id"], cat["amazon_node_id"], args.top_n)
        print(f"Ingested {len(ingested)} books")
    else:
        print("Skipping ingest (using existing data)")

    start = date.fromisoformat(args.start_date) if args.start_date else None
    end = date.fromisoformat(args.end_date) if args.end_date else None

    print("\nStep 2: Running retroactive detection...")
    detections = run_backtest(cat["id"], start, end, args.step_days)
    print_results(detections)
