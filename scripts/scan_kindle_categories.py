import argparse
import logging
import math
import time
from datetime import date, datetime, timezone
from typing import Any, Callable

import requests

from config.settings import KEEPA_API_KEY, KINDLE_BESTSELLER_LIMIT
from db.app_config import count_tracked_kindle_rows, record_kindle_keepa_success
from db.connection import execute_batch, execute_query, execute_write
from scripts.backfill_keepa import (
    CSV_AMAZON_PRICE,
    CSV_NEW_PRICE,
    CSV_RATING,
    CSV_REVIEW_COUNT,
    CSV_SALES_RANK,
    KEEPA_EPOCH_OFFSET,
    aggregate_daily,
    parse_interleaved,
)
from scripts.progress import emit_job_progress
from sources.keepa_client import KeepaClient

logger = logging.getLogger(__name__)

_category_name_cache: dict[str, str] = {}

KEEPA_CLIENT = KeepaClient(api_key=KEEPA_API_KEY, raise_on_error=True)
DEFAULT_TOP_N = KINDLE_BESTSELLER_LIMIT


def run_shared_kindle_scan(
    categories: list[dict[str, Any]],
    *,
    top_n: int = DEFAULT_TOP_N,
    today_only: bool = False,
    force: bool = False,
    progress_sender: Callable[..., None] | None = emit_job_progress,
    print_summary: bool = False,
) -> dict[str, Any]:
    if not categories:
        return {
            "categories_requested": 0,
            "categories_scanned": 0,
            "unique_asins": 0,
            "rows_written": 0,
            "category_rows": {},
        }

    total_categories = len(categories)
    if print_summary:
        print(f"Scanning {total_categories} tracked categories...")
    if progress_sender:
        progress_sender(
            stage="Pulling Kindle rankings",
            progress_current=0,
            progress_total=total_categories,
            message=f"Starting Keepa scan for {total_categories} categories",
        )

    today = date.today()
    category_asins: dict[int, list[str]] = {}
    category_meta: dict[int, dict] = {}
    all_unique_asins: set[str] = set()
    total_slots = 0

    for idx, cat in enumerate(categories, start=1):
        cat_id = cat["id"]
        node_id = cat["amazon_node_id"]
        cat_name = cat["category_name"]

        if progress_sender:
            progress_sender(
                stage="Collecting bestseller lists",
                progress_current=idx - 1,
                progress_total=total_categories,
                message=f"Fetching bestsellers for {cat_name}",
            )

        if not force:
            existing = execute_query(
                "SELECT COUNT(*) as cnt FROM kindle_ranking WHERE category_id = %s AND snapshot_date = %s",
                (cat_id, today),
            )
            threshold = _completion_threshold(top_n)
            if existing and existing[0]["cnt"] >= threshold:
                logger.info(
                    "  Category '%s' already has %d rankings (>= %d), skipping",
                    cat_name,
                    existing[0]["cnt"],
                    threshold,
                )
                continue

        asins = fetch_best_sellers(node_id)
        if not asins:
            logger.warning("  No best sellers returned for %s", cat_name)
            continue
        asins = asins[:top_n]
        category_asins[cat_id] = asins
        category_meta[cat_id] = cat
        total_slots += len(asins)
        all_unique_asins.update(asins)
        time.sleep(1)

    unique_count = len(all_unique_asins)
    saved_pct = round((1 - unique_count / max(total_slots, 1)) * 100, 1)
    logger.info(
        "Dedup: %d unique ASINs from %d category slots (%.1f%% saved)",
        unique_count,
        total_slots,
        saved_pct,
    )

    if progress_sender and unique_count:
        progress_sender(
            stage="Fetching product data",
            progress_current=0,
            progress_total=unique_count,
            message=f"Fetching {unique_count} unique products from Keepa",
        )

    products_by_asin: dict[str, dict] = {}
    asin_list = sorted(all_unique_asins)
    batch_size = 20
    for i in range(0, len(asin_list), batch_size):
        batch = asin_list[i : i + batch_size]
        logger.info(
            "  Fetching product batch %d-%d of %d",
            i + 1,
            i + len(batch),
            len(asin_list),
        )

        try:
            products = fetch_products_batch(batch)
            for p in products:
                asin = p.get("asin", "")
                if asin:
                    products_by_asin[asin] = p
        except Exception as e:
            logger.error("  Failed to fetch batch: %s", e)

        if progress_sender:
            progress_sender(
                stage="Fetching product data",
                progress_current=min(i + len(batch), unique_count),
                progress_total=unique_count,
                message=f"Fetched {min(i + len(batch), unique_count)}/{unique_count} products",
            )
        time.sleep(1)

    grand_total = 0
    category_rows: dict[str, int] = {}
    for idx, (cat_id, asins) in enumerate(category_asins.items(), start=1):
        cat = category_meta[cat_id]
        cat_name = cat["category_name"]

        if progress_sender:
            progress_sender(
                stage="Storing rankings",
                progress_current=idx - 1,
                progress_total=len(category_asins),
                message=f"Storing {cat_name}",
            )

        cat_total = 0
        for rank_pos, asin in enumerate(asins, start=1):
            product = products_by_asin.get(asin)
            if not product:
                continue
            price = extract_current_price(product)
            csv_data = product.get("csv", [])
            bsr = None
            if len(csv_data) > CSV_SALES_RANK and csv_data[CSV_SALES_RANK]:
                pairs = parse_interleaved(csv_data[CSV_SALES_RANK])
                if pairs:
                    _, bsr = pairs[-1]

            book_id = upsert_book(product, price)
            if book_id is None:
                continue
            insert_ranking(book_id, cat_id, rank_pos, bsr, price, today)
            history_rows = store_bsr_history(
                product, book_id, cat_id, today_only=today_only
            )
            cat_total += history_rows + 1

        category_rows[cat_name] = cat_total
        grand_total += cat_total
        if print_summary:
            print(f"  {cat_name}: {cat_total} rows")
        if progress_sender:
            progress_sender(
                stage="Storing rankings",
                progress_current=idx,
                progress_total=len(category_asins),
                message=f"Finished {cat_name}",
            )

    if progress_sender:
        progress_sender(
            stage="Pulling Kindle rankings",
            progress_current=total_categories,
            progress_total=total_categories,
            message="Keepa category scan complete",
        )
    if print_summary:
        print(f"\nDone. {grand_total} total rows across {len(categories)} categories.")

    return {
        "categories_requested": total_categories,
        "categories_scanned": len(category_asins),
        "unique_asins": unique_count,
        "rows_written": grand_total,
        "category_rows": category_rows,
    }


def get_tracked_categories():
    return execute_query(
        "SELECT id, amazon_node_id, category_name FROM kindle_category WHERE tracked = TRUE"
    )


def mark_keepa_success_if_present(
    source: str,
    category_details: dict[str, int] | None = None,
    grand_total: int | None = None,
):
    today = date.today()
    tracked_rows = count_tracked_kindle_rows(today)
    if tracked_rows <= 0:
        logger.warning(
            "Keepa scan finished but found 0 tracked kindle_ranking rows for %s",
            today,
        )
        return
    metadata: dict = {"tracked_rows_for_date": tracked_rows}
    if category_details is not None:
        metadata["categories"] = category_details
    if grand_total is not None:
        metadata["grand_total"] = grand_total
    record_kindle_keepa_success(
        scan_date=today,
        source=source,
        metadata=metadata,
    )
    logger.info(
        "Recorded Keepa success checkpoint for %s (%d tracked rows)",
        today,
        tracked_rows,
    )


def fetch_best_sellers(node_id):
    return KEEPA_CLIENT.fetch_bestsellers(node_id)


def fetch_products_batch(asins):
    return KEEPA_CLIENT.fetch_products(asins)


def keepa_minutes_to_date(keepa_min):
    unix_ms = (keepa_min + KEEPA_EPOCH_OFFSET) * 60000
    return datetime.fromtimestamp(unix_ms / 1000, tz=timezone.utc).date()


def extract_current_price(product):
    csv_data = product.get("csv", [])
    for idx in [CSV_AMAZON_PRICE, CSV_NEW_PRICE]:
        if len(csv_data) > idx and csv_data[idx]:
            pairs = parse_interleaved(csv_data[idx])
            if pairs:
                _, val = pairs[-1]
                if val > 0:
                    return val / 100.0
    return None


def upsert_book(product, price):
    asin = product.get("asin", "")
    title = product.get("title", "Unknown")
    author = product.get("author", "")
    is_ku = product.get("isKindleUnlimited", False)

    csv_data = product.get("csv", [])
    rating = None
    if len(csv_data) > CSV_RATING and csv_data[CSV_RATING]:
        pairs = parse_interleaved(csv_data[CSV_RATING])
        if pairs:
            _, val = pairs[-1]
            rating = val / 10.0

    review_count = None
    if len(csv_data) > CSV_REVIEW_COUNT and csv_data[CSV_REVIEW_COUNT]:
        pairs = parse_interleaved(csv_data[CSV_REVIEW_COUNT])
        if pairs:
            _, val = pairs[-1]
            review_count = val

    rows = execute_write(
        """
        INSERT INTO kindle_book (asin, title, author, kindle_unlimited, star_rating, review_count, price)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (asin) DO UPDATE SET
            title = EXCLUDED.title,
            author = EXCLUDED.author,
            kindle_unlimited = EXCLUDED.kindle_unlimited,
            star_rating = COALESCE(EXCLUDED.star_rating, kindle_book.star_rating),
            review_count = COALESCE(EXCLUDED.review_count, kindle_book.review_count),
            price = COALESCE(EXCLUDED.price, kindle_book.price)
        RETURNING id
        """,
        (asin, title, author, is_ku, rating, review_count, price),
    )
    return rows[0]["id"] if rows else None


def insert_ranking(book_id, category_db_id, rank_position, bsr, price, snapshot_date):
    execute_write(
        """
        INSERT INTO kindle_ranking (book_id, category_id, rank_position, bsr, price, snapshot_date)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (book_id, category_id, snapshot_date) DO UPDATE SET
            rank_position = EXCLUDED.rank_position,
            bsr = EXCLUDED.bsr,
            price = EXCLUDED.price,
            captured_at = NOW()
        """,
        (book_id, category_db_id, rank_position, bsr, price, snapshot_date),
    )


def _get_or_create_category(amazon_node_id, cat_name=None):
    rows = execute_query(
        "SELECT id FROM kindle_category WHERE amazon_node_id = %s",
        [str(amazon_node_id)],
    )
    if rows:
        return rows[0]["id"]
    label = cat_name or f"cat_{amazon_node_id}"
    result = execute_write(
        """
        INSERT INTO kindle_category (amazon_node_id, category_path, category_name, tracked)
        VALUES (%s, %s, %s, FALSE)
        ON CONFLICT (amazon_node_id) DO UPDATE SET category_name = EXCLUDED.category_name
        RETURNING id
        """,
        (str(amazon_node_id), f"Kindle Store > {label}", label),
    )
    return result[0]["id"] if result else None


def _resolve_category_names(cat_ids):
    names = {}
    to_fetch = []
    for cid in cat_ids:
        key = str(cid)
        if key in _category_name_cache:
            names[key] = _category_name_cache[key]
        else:
            to_fetch.append(cid)

    if not to_fetch:
        return names

    for cid in to_fetch:
        key = str(cid)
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
                cat = data.get("categories", {}).get(key, {})
                name = cat.get("name", f"cat_{cid}")
            else:
                name = f"cat_{cid}"
            time.sleep(0.3)
        except Exception:
            name = f"cat_{cid}"
        _category_name_cache[key] = name
        names[key] = name
    return names


MIN_HISTORY_POINTS = 7

BSR_UPSERT_SQL = """
    INSERT INTO kindle_ranking (book_id, category_id, rank_position, bsr, price, snapshot_date)
    VALUES (%s, %s, %s, %s, %s, %s)
    ON CONFLICT (book_id, category_id, snapshot_date) DO UPDATE SET
        bsr = LEAST(kindle_ranking.bsr, EXCLUDED.bsr),
        price = COALESCE(EXCLUDED.price, kindle_ranking.price),
        captured_at = NOW()
"""


def _get_history_counts(book_id, category_ids):
    if not category_ids:
        return {}
    rows = execute_query(
        """
        SELECT category_id, COUNT(*) as cnt
        FROM kindle_ranking
        WHERE book_id = %s AND bsr IS NOT NULL
          AND snapshot_date >= CURRENT_DATE - INTERVAL '90 days'
          AND category_id = ANY(%s)
        GROUP BY category_id
        """,
        (book_id, list(category_ids)),
    )
    return {r["category_id"]: r["cnt"] for r in rows}


def _completion_threshold(top_n: int) -> int:
    return max(1, math.ceil(top_n * 0.8))


def store_bsr_history(product, book_id, category_db_id, today_only=False):
    csv_data = product.get("csv", [])
    today = date.today()

    price_daily = {}
    for price_idx in [CSV_AMAZON_PRICE, CSV_NEW_PRICE]:
        if len(csv_data) > price_idx and csv_data[price_idx]:
            pairs = parse_interleaved(csv_data[price_idx])
            for d, val in pairs:
                if val > 0:
                    price_cents = val / 100.0
                    if d not in price_daily or price_cents < price_daily[d]:
                        price_daily[d] = price_cents

    # Resolve all subcategory DB IDs first so we can batch-check history
    sub_categories = {}
    sales_ranks = product.get("salesRanks", {})
    if sales_ranks:
        cat_names = _resolve_category_names(list(sales_ranks.keys()))
        for cat_id_str, arr in sales_ranks.items():
            pairs = parse_interleaved(arr)
            daily = aggregate_daily(pairs)
            if not daily:
                continue
            cat_label = cat_names.get(str(cat_id_str), f"cat_{cat_id_str}")
            sub_cat_db_id = _get_or_create_category(cat_id_str, cat_label)
            if sub_cat_db_id is None:
                continue
            sub_categories[sub_cat_db_id] = daily

    # Single query: get history counts for all categories this book touches
    all_cat_ids = {category_db_id} | set(sub_categories.keys())
    if today_only:
        history_counts = _get_history_counts(book_id, all_cat_ids)
    else:
        history_counts = {}

    batch_params = []

    if len(csv_data) > CSV_SALES_RANK and csv_data[CSV_SALES_RANK]:
        bsr_pairs = parse_interleaved(csv_data[CSV_SALES_RANK])
        daily_bsr = aggregate_daily(bsr_pairs)
        skip_cat = (
            today_only and history_counts.get(category_db_id, 0) >= MIN_HISTORY_POINTS
        )
        for d in sorted(daily_bsr):
            if skip_cat and d != today:
                continue
            batch_params.append(
                (book_id, category_db_id, 0, daily_bsr[d], price_daily.get(d), d)
            )

    for sub_cat_db_id, daily in sub_categories.items():
        skip_sub = (
            today_only and history_counts.get(sub_cat_db_id, 0) >= MIN_HISTORY_POINTS
        )
        for d in sorted(daily):
            if skip_sub and d != today:
                continue
            batch_params.append(
                (book_id, sub_cat_db_id, 0, daily[d], price_daily.get(d), d)
            )

    if batch_params:
        return execute_batch(BSR_UPSERT_SQL, batch_params)

    return 0


def scan_category(
    category_db_id,
    node_id,
    category_name,
    top_n=DEFAULT_TOP_N,
    today_only=False,
    force=False,
):
    logger.info(
        "Scanning category: %s (node %s, top %d, today_only=%s, force=%s)",
        category_name,
        node_id,
        top_n,
        today_only,
        force,
    )

    today = date.today()
    if not force:
        existing = execute_query(
            "SELECT COUNT(*) as cnt FROM kindle_ranking WHERE category_id = %s AND snapshot_date = %s",
            (category_db_id, today),
        )
        threshold = _completion_threshold(top_n)
        if existing and existing[0]["cnt"] >= threshold:
            logger.info(
                "  Category '%s' already has %d rankings for today (>= %d threshold), skipping",
                category_name,
                existing[0]["cnt"],
                threshold,
            )
            return 0

    asins = fetch_best_sellers(node_id)
    if not asins:
        logger.warning("  No best sellers returned for %s", category_name)
        return 0

    asins = asins[:top_n]
    logger.info("  Got %d ASINs from best sellers list", len(asins))

    total_rows = 0

    batch_size = 20
    for i in range(0, len(asins), batch_size):
        batch = asins[i : i + batch_size]
        logger.info(
            "  Fetching product batch %d-%d of %d", i + 1, i + len(batch), len(asins)
        )

        try:
            products = fetch_products_batch(batch)
        except Exception as e:
            logger.error("  Failed to fetch batch: %s", e)
            time.sleep(2)
            continue

        for rank_pos, product in enumerate(products, start=i + 1):
            asin = product.get("asin", "")
            title = product.get("title", "Unknown")
            price = extract_current_price(product)

            csv_data = product.get("csv", [])
            bsr = None
            if len(csv_data) > CSV_SALES_RANK and csv_data[CSV_SALES_RANK]:
                pairs = parse_interleaved(csv_data[CSV_SALES_RANK])
                if pairs:
                    _, bsr = pairs[-1]

            book_id = upsert_book(product, price)
            if book_id is None:
                logger.warning("  Failed to upsert book %s", asin)
                continue

            insert_ranking(book_id, category_db_id, rank_pos, bsr, price, today)

            history_rows = store_bsr_history(
                product, book_id, category_db_id, today_only=today_only
            )
            total_rows += history_rows + 1

            logger.info(
                "    #%d %s by %s | BSR=%s price=$%s | %d history rows",
                rank_pos,
                title[:50],
                product.get("author", "?")[:30],
                bsr,
                price,
                history_rows,
            )

        time.sleep(1)

    logger.info(
        "  Category %s complete: %d total rows stored", category_name, total_rows
    )
    return total_rows


if __name__ == "__main__":  # pylint: disable=invalid-name
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    if not KEEPA_API_KEY:
        print("KEEPA_API_KEY not set in environment")
        raise SystemExit(1)

    parser = argparse.ArgumentParser(
        description="Scan Kindle bestseller categories via Keepa"
    )
    parser.add_argument(
        "--category-id", type=int, help="Single kindle_category.id to scan"
    )
    parser.add_argument(
        "--node-id", type=str, help="Amazon node ID (alternative to --category-id)"
    )
    parser.add_argument(
        "--all", action="store_true", help="Scan all tracked categories"
    )
    parser.add_argument(
        "--top-n",
        type=int,
        default=DEFAULT_TOP_N,
        help=f"Number of top books per category (default {DEFAULT_TOP_N})",
    )
    parser.add_argument(
        "--today-only",
        action="store_true",
        help="Only store today's BSR snapshot (skip re-writing full history)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Bypass skip check and re-scan even if category already has data for today",
    )
    args = parser.parse_args()

    if not args.category_id and not args.node_id and not args.all:
        parser.error("Provide --category-id, --node-id, or --all")

    if args.all:
        categories = get_tracked_categories()
        if not categories:
            print("No tracked categories found. Run `just setup` to seed categories.")
            raise SystemExit(1)

        summary = run_shared_kindle_scan(
            categories,
            top_n=args.top_n,
            today_only=args.today_only,
            force=args.force,
            print_summary=True,
        )
        mark_keepa_success_if_present(
            source="scripts.scan_kindle_categories",
            category_details=summary.get("category_rows"),
            grand_total=summary.get("rows_written"),
        )
    elif args.category_id:
        cats = execute_query(
            "SELECT id, amazon_node_id, category_name FROM kindle_category WHERE id = %s",
            [args.category_id],
        )
        if not cats:
            print(f"Category ID {args.category_id} not found")
            raise SystemExit(1)
        cat = cats[0]
        emit_job_progress(
            stage="Pulling Kindle rankings",
            progress_current=0,
            progress_total=1,
            message=f"Scanning {cat['category_name']}",
        )
        rows_stored = scan_category(
            cat["id"],
            cat["amazon_node_id"],
            cat["category_name"],
            args.top_n,
            today_only=args.today_only,
            force=args.force,
        )
        mark_keepa_success_if_present(source="scripts.scan_kindle_categories")
        emit_job_progress(
            stage="Pulling Kindle rankings",
            progress_current=1,
            progress_total=1,
            message=f"Finished {cat['category_name']}",
        )
        print(f"\nDone. {rows_stored} rows stored for {cat['category_name']}.")
    elif args.node_id:
        cats = execute_query(
            "SELECT id, amazon_node_id, category_name FROM kindle_category WHERE amazon_node_id = %s",
            [args.node_id],
        )
        if not cats:
            print(f"Node ID {args.node_id} not found in kindle_category table")
            raise SystemExit(1)
        cat = cats[0]
        emit_job_progress(
            stage="Pulling Kindle rankings",
            progress_current=0,
            progress_total=1,
            message=f"Scanning {cat['category_name']}",
        )
        rows_stored = scan_category(
            cat["id"],
            cat["amazon_node_id"],
            cat["category_name"],
            args.top_n,
            today_only=args.today_only,
            force=args.force,
        )
        mark_keepa_success_if_present(source="scripts.scan_kindle_categories")
        emit_job_progress(
            stage="Pulling Kindle rankings",
            progress_current=1,
            progress_total=1,
            message=f"Finished {cat['category_name']}",
        )
        print(f"\nDone. {rows_stored} rows stored for {cat['category_name']}.")
