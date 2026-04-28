import logging
from datetime import date, timedelta

from db.connection import execute_query

logger = logging.getLogger(__name__)

MIN_BSR_IMPROVEMENT = 0.5
MIN_VELOCITY_RATIO = 1.5
PROMO_PRICE_DROP_THRESHOLD = 0.3
PROMO_PRICE_FLOOR = 1.00


def _mean(values):
    if not values:
        return 0.0
    return sum(values) / len(values)


def get_book_bsr_history(book_id, category_id, as_of_date, days=90):
    start_date = as_of_date - timedelta(days=days)
    rows = execute_query(
        """
        SELECT snapshot_date, bsr, price
        FROM kindle_ranking
        WHERE book_id = %s AND category_id = %s
          AND snapshot_date <= %s
          AND snapshot_date >= %s
          AND bsr IS NOT NULL
        ORDER BY snapshot_date ASC
        """,
        (book_id, category_id, as_of_date, start_date),
    )
    return rows


def _analyze_book_in_category(
    book_id, asin, title, author, category_id, category_name, as_of_date
):
    history = get_book_bsr_history(book_id, category_id, as_of_date, days=90)
    if len(history) < 7:
        return None

    bsr_values = [int(r["bsr"]) for r in history]
    prices = [float(r["price"]) for r in history if r["price"] is not None]

    recent_7d = [
        int(r["bsr"])
        for r in history
        if r["snapshot_date"] >= as_of_date - timedelta(days=7)
    ]
    recent_30d = [
        int(r["bsr"])
        for r in history
        if r["snapshot_date"] >= as_of_date - timedelta(days=30)
    ]

    if not recent_7d or not recent_30d:
        return None

    avg_7d = _mean(recent_7d)
    avg_30d = _mean(recent_30d)
    current_bsr = bsr_values[-1]

    if avg_30d <= 0:
        return None
    bsr_improvement = (avg_30d - avg_7d) / avg_30d

    if bsr_improvement < MIN_BSR_IMPROVEMENT:
        return None

    velocity_ratio = avg_30d / avg_7d if avg_7d > 0 else 1.0
    if velocity_ratio < MIN_VELOCITY_RATIO:
        return None

    is_likely_promo = False
    price_current = prices[-1] if prices else None
    price_30d_avg = None

    if prices:
        recent_prices = [
            float(r["price"])
            for r in history
            if r["price"] is not None
            and r["snapshot_date"] >= as_of_date - timedelta(days=30)
        ]
        older_prices = [
            float(r["price"])
            for r in history
            if r["price"] is not None
            and r["snapshot_date"] < as_of_date - timedelta(days=30)
        ]

        price_30d_avg = _mean(recent_prices) if recent_prices else None

        if price_current is not None and older_prices:
            avg_old_price = _mean(older_prices)
            if avg_old_price > 0:
                price_drop = (avg_old_price - price_current) / avg_old_price
                if price_drop > PROMO_PRICE_DROP_THRESHOLD:
                    is_likely_promo = True

        if price_current is not None and price_current < PROMO_PRICE_FLOOR:
            is_likely_promo = True

    spike_type = "promo" if is_likely_promo else "organic"

    logger.info(
        "BSR spike detected: %s by %s in %s | BSR %d -> %d (%.0f%% improvement) | %s",
        title,
        author,
        category_name,
        int(avg_30d),
        current_bsr,
        bsr_improvement * 100,
        spike_type,
    )

    return {
        "book_id": book_id,
        "category_id": category_id,
        "category_name": category_name,
        "asin": asin,
        "title": title,
        "author": author,
        "alert_type": "bsr_spike",
        "spike_type": spike_type,
        "bsr_current": current_bsr,
        "bsr_7d_avg": round(avg_7d, 1),
        "bsr_30d_avg": round(avg_30d, 1),
        "bsr_improvement": round(bsr_improvement, 4),
        "price_current": price_current,
        "price_30d_avg": round(price_30d_avg, 2) if price_30d_avg else None,
        "is_likely_promo": is_likely_promo,
        "detected_date": as_of_date,
    }


def detect_bsr_spikes(category_id, as_of_date=None):
    if as_of_date is None:
        as_of_date = date.today()

    start_date = as_of_date - timedelta(days=90)
    books = execute_query(
        """
        SELECT DISTINCT kr.book_id, kb.asin, kb.title, kb.author
        FROM kindle_ranking kr
        JOIN kindle_book kb ON kb.id = kr.book_id
        WHERE kr.category_id = %s
          AND kr.snapshot_date >= %s
          AND kr.snapshot_date <= %s
        """,
        (category_id, start_date, as_of_date),
    )

    if not books:
        logger.info("No books with rankings in category %s", category_id)
        return []

    cat_row = execute_query(
        "SELECT category_name FROM kindle_category WHERE id = %s", [category_id]
    )
    cat_name = cat_row[0]["category_name"] if cat_row else f"category {category_id}"

    alerts = []
    for book in books:
        alert = _analyze_book_in_category(
            book["book_id"],
            book["asin"],
            book["title"],
            book["author"],
            category_id,
            cat_name,
            as_of_date,
        )
        if alert:
            alerts.append(alert)

    logger.info(
        "Detected %d BSR spikes in %s as of %s", len(alerts), cat_name, as_of_date
    )
    return alerts


def detect_bsr_spikes_all_subcategories(scan_category_id, as_of_date=None):
    if as_of_date is None:
        as_of_date = date.today()

    start_date = as_of_date - timedelta(days=90)
    rows = execute_query(
        """
        WITH scan_books AS (
            SELECT DISTINCT kr.book_id, kb.asin, kb.title, kb.author
            FROM kindle_ranking kr
            JOIN kindle_book kb ON kb.id = kr.book_id
            WHERE kr.category_id = %s
              AND kr.snapshot_date >= %s
              AND kr.snapshot_date <= %s
        ),
        category_history AS (
            SELECT sb.book_id, sb.asin, sb.title, sb.author,
                   kr.category_id, kc.category_name,
                   kr.snapshot_date, kr.bsr, kr.price
            FROM scan_books sb
            JOIN kindle_ranking kr ON kr.book_id = sb.book_id
            JOIN kindle_category kc ON kc.id = kr.category_id
            WHERE kr.snapshot_date >= %s
              AND kr.snapshot_date <= %s
              AND kr.bsr IS NOT NULL
        ),
        aggregates AS (
            SELECT book_id, asin, title, author, category_id, category_name,
                   COUNT(*) AS points_90d,
                   AVG(bsr) FILTER (WHERE snapshot_date >= %s) AS avg_7d,
                   AVG(bsr) FILTER (WHERE snapshot_date >= %s) AS avg_30d,
                   (ARRAY_AGG(bsr ORDER BY snapshot_date DESC))[1] AS current_bsr,
                   (ARRAY_AGG(price ORDER BY snapshot_date DESC)
                       FILTER (WHERE price IS NOT NULL))[1] AS price_current,
                   AVG(price) FILTER (
                       WHERE price IS NOT NULL AND snapshot_date >= %s
                   ) AS price_30d_avg,
                   AVG(price) FILTER (
                       WHERE price IS NOT NULL AND snapshot_date < %s
                   ) AS price_old_avg
            FROM category_history
            GROUP BY book_id, asin, title, author, category_id, category_name
        )
        SELECT *
        FROM aggregates
        WHERE points_90d >= 7
          AND avg_7d IS NOT NULL
          AND avg_30d IS NOT NULL
          AND avg_30d > 0
          AND ((avg_30d - avg_7d) / avg_30d) >= %s
          AND (avg_30d / NULLIF(avg_7d, 0)) >= %s
        """,
        (
            scan_category_id,
            start_date,
            as_of_date,
            start_date,
            as_of_date,
            as_of_date - timedelta(days=7),
            as_of_date - timedelta(days=30),
            as_of_date - timedelta(days=30),
            as_of_date - timedelta(days=30),
            MIN_BSR_IMPROVEMENT,
            MIN_VELOCITY_RATIO,
        ),
    )

    if not rows:
        return []

    alerts = []
    for row in rows:
        avg_7d = float(row["avg_7d"])
        avg_30d = float(row["avg_30d"])
        bsr_improvement = (avg_30d - avg_7d) / avg_30d
        velocity_ratio = avg_30d / avg_7d if avg_7d > 0 else 1.0
        if bsr_improvement < MIN_BSR_IMPROVEMENT or velocity_ratio < MIN_VELOCITY_RATIO:
            continue

        price_current = (
            float(row["price_current"])
            if row.get("price_current") is not None
            else None
        )
        price_30d_avg = (
            float(row["price_30d_avg"])
            if row.get("price_30d_avg") is not None
            else None
        )
        price_old_avg = (
            float(row["price_old_avg"])
            if row.get("price_old_avg") is not None
            else None
        )

        is_likely_promo = False
        if price_current is not None and price_old_avg and price_old_avg > 0:
            price_drop = (price_old_avg - price_current) / price_old_avg
            if price_drop > PROMO_PRICE_DROP_THRESHOLD:
                is_likely_promo = True
        if price_current is not None and price_current < PROMO_PRICE_FLOOR:
            is_likely_promo = True

        spike_type = "promo" if is_likely_promo else "organic"
        current_bsr = int(row["current_bsr"])
        logger.info(
            "BSR spike detected: %s by %s in %s | BSR %d -> %d "
            "(%.0f%% improvement) | %s",
            row["title"],
            row["author"],
            row["category_name"],
            int(avg_30d),
            current_bsr,
            bsr_improvement * 100,
            spike_type,
        )
        alerts.append(
            {
                "book_id": row["book_id"],
                "category_id": row["category_id"],
                "category_name": row["category_name"],
                "asin": row["asin"],
                "title": row["title"],
                "author": row["author"],
                "alert_type": "bsr_spike",
                "spike_type": spike_type,
                "bsr_current": current_bsr,
                "bsr_7d_avg": round(avg_7d, 1),
                "bsr_30d_avg": round(avg_30d, 1),
                "bsr_improvement": round(bsr_improvement, 4),
                "price_current": price_current,
                "price_30d_avg": round(price_30d_avg, 2) if price_30d_avg else None,
                "is_likely_promo": is_likely_promo,
                "detected_date": as_of_date,
            }
        )

    best_by_book = {}
    all_by_book = {}
    for a in alerts:
        asin = a["asin"]
        if asin not in all_by_book:
            all_by_book[asin] = []
        all_by_book[asin].append(a)
        if (
            asin not in best_by_book
            or a["bsr_improvement"] > best_by_book[asin]["bsr_improvement"]
        ):
            best_by_book[asin] = a

    for asin, alert in best_by_book.items():
        spiking_cats = [
            {
                "category": a["category_name"],
                "category_id": a["category_id"],
                "improvement": f"{a['bsr_improvement']:.0%}",
                "bsr": a["bsr_current"],
                "type": a["spike_type"],
            }
            for a in sorted(all_by_book[asin], key=lambda x: -x["bsr_improvement"])
        ]
        alert["spiking_categories"] = spiking_cats

    result = list(best_by_book.values())
    logger.info(
        "Detected %d books with BSR spikes across subcategories as of %s",
        len(result),
        as_of_date,
    )
    return result
