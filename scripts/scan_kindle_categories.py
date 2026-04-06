import argparse
import logging
import math
import time
from datetime import date, datetime, timezone
from typing import Any, Callable

import requests

from config.settings import KEEPA_API_KEY, KINDLE_BESTSELLER_LIMIT
from db.app_config import (
    count_tracked_kindle_rows,
    record_kindle_keepa_resume_state,
    record_kindle_keepa_success,
)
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
from sources.keepa_client import KeepaClient, KeepaQuotaExhausted

logger = logging.getLogger(__name__)

_category_name_cache: dict[str, str] = {}

KEEPA_CLIENT = KeepaClient(api_key=KEEPA_API_KEY, raise_on_error=True)
DEFAULT_TOP_N = KINDLE_BESTSELLER_LIMIT
MAX_REFILL_WAIT_MINUTES = 45
REFILL_WAIT_BUFFER_SECONDS = 15


def _quota_details(exc: Exception) -> dict[str, int | str | None] | None:
    if isinstance(exc, KeepaQuotaExhausted):
        return {
            "reason": "keepa_tokens_exhausted",
            "refill_in_minutes": exc.refill_in_minutes,
            "tokens_left": exc.tokens_left,
            "message": str(exc).strip() or "Keepa tokens exhausted",
        }
    refill_in = getattr(exc, "refill_in_minutes", None)
    tokens_left = getattr(exc, "tokens_left", None)
    if refill_in is not None or tokens_left is not None:
        return {
            "reason": "keepa_tokens_exhausted",
            "refill_in_minutes": refill_in,
            "tokens_left": tokens_left,
            "message": str(exc).strip() or "Keepa tokens exhausted",
        }
    if not isinstance(exc, requests.RequestException):
        return None
    message = str(exc).strip()
    lowered = message.lower()
    looks_like_quota = (
        "keepa" in lowered
        and "token" in lowered
        and ("exhaust" in lowered or "refill" in lowered)
    )
    if not looks_like_quota:
        return None
    return {
        "reason": "keepa_tokens_exhausted",
        "refill_in_minutes": refill_in,
        "tokens_left": tokens_left,
        "message": message or "Keepa tokens exhausted",
    }


def _refill_wait_seconds(refill_in_minutes: int | None) -> int | None:
    if refill_in_minutes is None:
        return None
    if refill_in_minutes > MAX_REFILL_WAIT_MINUTES:
        return None
    return max(0, int(refill_in_minutes) * 60 + REFILL_WAIT_BUFFER_SECONDS)


def _refresh_precomputed_display_categories(book_ids) -> None:
    deduped_book_ids: list[int] = []
    seen: set[int] = set()
    for book_id in book_ids:
        try:
            parsed = int(book_id)
        except (TypeError, ValueError):
            continue
        if parsed in seen:
            continue
        seen.add(parsed)
        deduped_book_ids.append(parsed)

    if not deduped_book_ids:
        return

    from api.services.kindle_categories import _tracking_categories_for_book_ids

    display_categories = _tracking_categories_for_book_ids(deduped_book_ids)
    execute_batch(
        """
        UPDATE kindle_book
        SET display_category = %s
        WHERE id = %s
        """,
        [(display_categories.get(book_id), book_id) for book_id in deduped_book_ids],
    )


def run_shared_kindle_scan(
    categories: list[dict[str, Any]],
    *,
    top_n: int = DEFAULT_TOP_N,
    today_only: bool = False,
    strict_today_only: bool = False,
    force: bool = False,
    progress_sender: Callable[..., None] | None = emit_job_progress,
    print_summary: bool = False,
) -> dict[str, Any]:
    if not categories:
        return {
            "status": "ok",
            "categories_requested": 0,
            "categories_scanned": 0,
            "categories_remaining": 0,
            "rows_written": 0,
            "category_rows": {},
        }

    total_categories = len(categories)
    total_progress_units = max(1, total_categories * max(1, top_n))
    if print_summary:
        print(f"Scanning {total_categories} tracked categories...")
    if progress_sender:
        progress_sender(
            stage="Pulling Kindle rankings",
            progress_current=0,
            progress_total=total_progress_units,
            message=f"Starting Keepa scan for {total_categories} categories",
        )

    today = date.today()
    grand_total = 0
    category_rows: dict[str, int] = {}
    categories_scanned = 0
    categories_requested = len(categories)
    books_processed = 0
    touched_book_ids: set[int] = set()

    for idx, cat in enumerate(categories):
        while True:
            if progress_sender:
                progress_sender(
                    stage="Pulling Kindle rankings",
                    progress_current=books_processed,
                    progress_total=total_progress_units,
                    message=f"Scanning {cat['category_name']}",
                )
            try:
                cat_total, category_book_count, category_book_ids = scan_category(
                    cat["id"],
                    cat["amazon_node_id"],
                    cat["category_name"],
                    top_n=top_n,
                    today_only=today_only,
                    strict_today_only=strict_today_only,
                    force=force,
                    progress_sender=progress_sender,
                    progress_current_base=books_processed,
                    progress_total=total_progress_units,
                )
                category_rows[cat["category_name"]] = cat_total
                grand_total += cat_total
                categories_scanned += 1
                books_processed += category_book_count
                touched_book_ids.update(category_book_ids)
                if print_summary:
                    print(f"  {cat['category_name']}: {cat_total} rows")
                if progress_sender:
                    progress_sender(
                        stage="Pulling Kindle rankings",
                        progress_current=books_processed,
                        progress_total=total_progress_units,
                        message=f"Finished {cat['category_name']}",
                    )
                break
            except Exception as exc:
                quota = _quota_details(exc)
                if quota is None:
                    raise
                wait_seconds = _refill_wait_seconds(
                    quota.get("refill_in_minutes")  # type: ignore[arg-type]
                )
                if wait_seconds is not None:
                    logger.warning(
                        "Keepa tokens exhausted while scanning %s; waiting %ss to resume",
                        cat["category_name"],
                        wait_seconds,
                    )
                    if progress_sender:
                        progress_sender(
                            stage="Waiting for Keepa refill",
                            progress_current=books_processed,
                            progress_total=total_progress_units,
                            message=(
                                f"Keepa tokens exhausted; waiting {wait_seconds}s before resuming "
                                f"{cat['category_name']}"
                            ),
                            eta_seconds=wait_seconds,
                        )
                    time.sleep(wait_seconds)
                    continue

                remaining_categories = categories[idx:]
                record_kindle_keepa_resume_state(
                    scan_date=today,
                    remaining_categories=remaining_categories,
                    top_n=top_n,
                    today_only=today_only,
                    force=force,
                    reason=str(quota["reason"]),
                    rows_written=grand_total,
                    categories_scanned=categories_scanned,
                    tokens_left=(
                        int(quota["tokens_left"])
                        if quota.get("tokens_left") is not None
                        else None
                    ),
                    refill_in_minutes=(
                        int(quota["refill_in_minutes"])
                        if quota.get("refill_in_minutes") is not None
                        else None
                    ),
                )
                if progress_sender:
                    progress_sender(
                        stage="Kindle scan deferred",
                        progress_current=books_processed,
                        progress_total=total_progress_units,
                        message=(
                            f"Keepa tokens exhausted; deferred {len(remaining_categories)} "
                            "categories to the next scheduled run"
                        ),
                    )
                if touched_book_ids:
                    if progress_sender:
                        progress_sender(
                            stage="Normalizing Kindle categories",
                            progress_current=0,
                            progress_total=len(touched_book_ids),
                            message=(
                                f"Refreshing display categories for "
                                f"{len(touched_book_ids)} books"
                            ),
                        )
                    _refresh_precomputed_display_categories(touched_book_ids)
                    if progress_sender:
                        progress_sender(
                            stage="Normalizing Kindle categories",
                            progress_current=len(touched_book_ids),
                            progress_total=len(touched_book_ids),
                            message="Stored display categories refreshed",
                        )
                return {
                    "status": "partial",
                    "reason": quota["reason"],
                    "categories_requested": categories_requested,
                    "categories_scanned": categories_scanned,
                    "categories_remaining": len(remaining_categories),
                    "rows_written": grand_total,
                    "category_rows": category_rows,
                    "tokens_left": quota.get("tokens_left"),
                    "refill_in_minutes": quota.get("refill_in_minutes"),
                }

    if progress_sender:
        completed_progress_total = max(1, books_processed)
        progress_sender(
            stage="Pulling Kindle rankings",
            progress_current=completed_progress_total,
            progress_total=completed_progress_total,
            message="Keepa category scan complete",
        )
    if touched_book_ids:
        if progress_sender:
            progress_sender(
                stage="Normalizing Kindle categories",
                progress_current=0,
                progress_total=len(touched_book_ids),
                message=(
                    f"Refreshing display categories for "
                    f"{len(touched_book_ids)} books"
                ),
            )
        _refresh_precomputed_display_categories(touched_book_ids)
        if progress_sender:
            progress_sender(
                stage="Normalizing Kindle categories",
                progress_current=len(touched_book_ids),
                progress_total=len(touched_book_ids),
                message="Stored display categories refreshed",
            )
    if print_summary:
        print(f"\nDone. {grand_total} total rows across {len(categories)} categories.")

    return {
        "status": "ok",
        "categories_requested": total_categories,
        "categories_scanned": categories_scanned,
        "categories_remaining": 0,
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


def store_bsr_history(
    product,
    book_id,
    category_db_id,
    today_only=False,
    strict_today_only=False,
):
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
    if today_only and not strict_today_only:
        history_counts = _get_history_counts(book_id, all_cat_ids)
    else:
        history_counts = {}

    batch_params = []

    if len(csv_data) > CSV_SALES_RANK and csv_data[CSV_SALES_RANK]:
        bsr_pairs = parse_interleaved(csv_data[CSV_SALES_RANK])
        daily_bsr = aggregate_daily(bsr_pairs)
        # Strict manual scans keep only today's snapshot. Plain today_only mode still
        # backfills sparse history until the category already has enough recent points.
        skip_cat = (
            today_only and history_counts.get(category_db_id, 0) >= MIN_HISTORY_POINTS
        )
        for d in sorted(daily_bsr):
            if strict_today_only and d != today:
                continue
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
            if strict_today_only and d != today:
                continue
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
    strict_today_only=False,
    force=False,
    progress_sender: Callable[..., None] | None = None,
    progress_current_base: int = 0,
    progress_total: int | None = None,
) -> tuple[int, int, set[int]]:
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
            return 0, 0, set()

    asins = fetch_best_sellers(node_id)
    if not asins:
        logger.warning("  No best sellers returned for %s", category_name)
        return 0, 0, set()

    asins = asins[:top_n]
    logger.info("  Got %d ASINs from best sellers list", len(asins))
    if progress_sender and progress_total is not None:
        progress_sender(
            stage="Pulling Kindle rankings",
            progress_current=progress_current_base,
            progress_total=progress_total,
            message=f"{category_name} 0/{len(asins)} books",
        )

    total_rows = 0
    touched_book_ids: set[int] = set()

    batch_size = 20
    for i in range(0, len(asins), batch_size):
        batch = asins[i : i + batch_size]
        logger.info(
            "  Fetching product batch %d-%d of %d", i + 1, i + len(batch), len(asins)
        )

        try:
            products = fetch_products_batch(batch)
        except KeepaQuotaExhausted:
            raise
        except Exception as e:
            if _quota_details(e) is not None:
                raise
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
            if isinstance(book_id, int):
                touched_book_ids.add(book_id)

            insert_ranking(book_id, category_db_id, rank_pos, bsr, price, today)

            history_rows = store_bsr_history(
                product,
                book_id,
                category_db_id,
                today_only=today_only,
                strict_today_only=strict_today_only,
            )
            total_rows += history_rows + 1

            if progress_sender and progress_total is not None:
                progress_sender(
                    stage="Pulling Kindle rankings",
                    progress_current=min(
                        progress_current_base + rank_pos, progress_total
                    ),
                    progress_total=progress_total,
                    message=f"{category_name} {rank_pos}/{len(asins)} books",
                )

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
    return total_rows, len(asins), touched_book_ids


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
        "--strict-today-only",
        action="store_true",
        help="For manual scans, write only the current-day snapshot without sparse-history catch-up",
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
            strict_today_only=args.strict_today_only,
            force=args.force,
            print_summary=True,
        )
        if summary.get("status") == "ok":
            mark_keepa_success_if_present(
                source="scripts.scan_kindle_categories",
                category_details=summary.get("category_rows"),
                grand_total=summary.get("rows_written"),
            )
        else:
            print(
                "\nPartial scan complete. "
                f"Deferred {summary.get('categories_remaining', 0)} categories "
                "until the next scheduled run."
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
        summary = run_shared_kindle_scan(
            [cat],
            top_n=args.top_n,
            today_only=args.today_only,
            strict_today_only=args.strict_today_only,
            force=args.force,
            progress_sender=emit_job_progress,
        )
        if summary.get("status") == "ok":
            mark_keepa_success_if_present(source="scripts.scan_kindle_categories")
        emit_job_progress(
            stage="Pulling Kindle rankings",
            progress_current=1,
            progress_total=1,
            message=f"Finished {cat['category_name']}",
        )
        print(
            f"\nDone. {summary.get('rows_written', 0)} rows stored for {cat['category_name']}."
        )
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
        summary = run_shared_kindle_scan(
            [cat],
            top_n=args.top_n,
            today_only=args.today_only,
            strict_today_only=args.strict_today_only,
            force=args.force,
            progress_sender=emit_job_progress,
        )
        if summary.get("status") == "ok":
            mark_keepa_success_if_present(source="scripts.scan_kindle_categories")
        emit_job_progress(
            stage="Pulling Kindle rankings",
            progress_current=1,
            progress_total=1,
            message=f"Finished {cat['category_name']}",
        )
        print(
            f"\nDone. {summary.get('rows_written', 0)} rows stored for {cat['category_name']}."
        )
