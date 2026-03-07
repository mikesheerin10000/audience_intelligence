import logging
from datetime import date, datetime, timedelta, timezone

import requests

from config.settings import ENSEMBLEDATA_API_TOKEN, SERPAPI_KEY
from db.connection import execute_query, execute_write

logger = logging.getLogger(__name__)

MIN_BSR_IMPROVEMENT = 0.5
MIN_VELOCITY_RATIO = 1.5
PROMO_PRICE_DROP_THRESHOLD = 0.3
PROMO_PRICE_FLOOR = 1.00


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


def _mean(values):
    if not values:
        return 0.0
    return sum(values) / len(values)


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

    # Find all books that appear in the scanned category
    books = execute_query(
        """
        SELECT DISTINCT kr.book_id, kb.asin, kb.title, kb.author
        FROM kindle_ranking kr
        JOIN kindle_book kb ON kb.id = kr.book_id
        WHERE kr.category_id = %s
          AND kr.snapshot_date >= %s
          AND kr.snapshot_date <= %s
        """,
        (scan_category_id, start_date, as_of_date),
    )

    if not books:
        return []

    alerts = []
    for book in books:
        # Find all categories this book has rankings in
        book_cats = execute_query(
            """
            SELECT DISTINCT kr.category_id, kc.category_name
            FROM kindle_ranking kr
            JOIN kindle_category kc ON kc.id = kr.category_id
            WHERE kr.book_id = %s
              AND kr.snapshot_date >= %s
              AND kr.snapshot_date <= %s
            """,
            (book["book_id"], start_date, as_of_date),
        )

        for cat in book_cats:
            alert = _analyze_book_in_category(
                book["book_id"],
                book["asin"],
                book["title"],
                book["author"],
                cat["category_id"],
                cat["category_name"],
                as_of_date,
            )
            if alert:
                alerts.append(alert)

    # Deduplicate: keep the best alert per book (highest improvement)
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

    # Attach list of all spiking categories to each alert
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


def _corroborate_google_trends(title, author):
    if not SERPAPI_KEY:
        return None
    try:
        search_term = f"{title} {author}" if author else title
        resp = requests.get(
            "https://serpapi.com/search.json",
            params={
                "engine": "google_trends",
                "q": search_term,
                "api_key": SERPAPI_KEY,
            },
            timeout=15,
        )
        if resp.status_code == 200:
            data = resp.json()
            interest = data.get("interest_over_time", {})
            timeline = interest.get("timeline_data", [])
            if timeline:
                recent_values = [
                    t["values"][0]["extracted_value"]
                    for t in timeline[-4:]
                    if t.get("values")
                ]
                if recent_values:
                    return {
                        "recent_avg": _mean(recent_values),
                        "data_points": len(timeline),
                    }
    except Exception as e:
        logger.warning("Google Trends corroboration failed for %s: %s", title, e)
    return None


def _corroborate_wikipedia(title):
    try:
        wiki_title = title.replace(" ", "_")
        today = date.today()
        start = (today - timedelta(days=30)).strftime("%Y%m%d00")
        end = today.strftime("%Y%m%d00")
        resp = requests.get(
            f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
            f"en.wikipedia/all-access/all-agents/{wiki_title}/daily/{start}/{end}",
            headers={"User-Agent": "audience-intelligence/1.0"},
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            items = data.get("items", [])
            if items:
                views = [i["views"] for i in items]
                return {
                    "avg_daily_views": round(_mean(views), 1),
                    "total_views": sum(views),
                    "data_points": len(views),
                }
    except Exception as e:
        logger.warning("Wikipedia corroboration failed for %s: %s", title, e)
    return None


def _corroborate_reddit(title):
    try:
        search_term = f'"{title}"'
        resp = requests.get(
            "https://www.reddit.com/search.json",
            params={"q": search_term, "sort": "new", "limit": 25, "t": "month"},
            headers={"User-Agent": "audience-intelligence:v1.0"},
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            posts = data.get("data", {}).get("children", [])
            if posts:
                subreddits = set()
                total_score = 0
                for p in posts:
                    pd = p.get("data", {})
                    subreddits.add(pd.get("subreddit", ""))
                    total_score += pd.get("score", 0)
                return {
                    "recent_posts": len(posts),
                    "unique_subreddits": len(subreddits),
                    "total_score": total_score,
                    "subreddits": list(subreddits)[:10],
                }
    except Exception as e:
        logger.warning("Reddit corroboration failed for %s: %s", title, e)
    return None


def _corroborate_tiktok(title):
    if not ENSEMBLEDATA_API_TOKEN:
        return None
    try:
        from sources.tiktok import (
            aggregate_posts_by_date,
            fetch_keyword_posts,
            get_top_posts,
        )

        posts = fetch_keyword_posts(title, period="7")
        if not posts:
            return None

        creators = set()
        total_views = 0
        total_likes = 0
        for p in posts:
            stats = p.get("stats") or {}
            total_views += int(stats.get("playCount") or stats.get("play_count") or 0)
            total_likes += int(stats.get("diggCount") or stats.get("digg_count") or 0)
            a = p.get("author") or {}
            aid = a.get("uniqueId") or a.get("unique_id") or ""
            if aid:
                creators.add(aid)

        daily = aggregate_posts_by_date(posts)

        # Bucket raw posts by date for per-day top posts
        posts_by_date: dict[date, list] = {}
        for p in posts:
            ct = p.get("createTime") or p.get("create_time")
            if not ct:
                continue
            try:
                dt = datetime.fromtimestamp(int(ct), tz=timezone.utc).date()
            except (ValueError, TypeError, OSError):
                try:
                    dt = datetime.fromisoformat(str(ct)).date()
                except ValueError:
                    continue
            posts_by_date.setdefault(dt, []).append(p)

        today = datetime.now(timezone.utc).date()
        daily_breakdown = []
        for i in range(7):
            dt = today - timedelta(days=6 - i)
            v = daily.get(dt)
            day_top = [
                p
                for p in get_top_posts(posts_by_date.get(dt, []), n=3)
                if p.get("id") and p.get("author")
            ]
            daily_breakdown.append(
                {
                    "date": str(dt),
                    "post_count": v["post_count"] if v else 0,
                    "total_views": v["total_views"] if v else 0,
                    "top_posts": day_top,
                }
            )

        top_posts = [
            p for p in get_top_posts(posts, n=3) if p.get("id") and p.get("author")
        ]

        return {
            "recent_posts": len(posts),
            "total_views": total_views,
            "total_likes": total_likes,
            "unique_creators": len(creators),
            "top_posts": top_posts,
            "daily_breakdown": daily_breakdown,
        }
    except Exception as e:
        logger.warning("TikTok corroboration failed for %s: %s", title, e)
    return None


def corroborate_spike(asin, title, author):
    from concurrent.futures import ThreadPoolExecutor, as_completed

    results = {}
    tasks = {
        "google_trends": lambda: _corroborate_google_trends(title, author),
        "wikipedia": lambda: _corroborate_wikipedia(title),
        "reddit": lambda: _corroborate_reddit(title),
        "tiktok": lambda: _corroborate_tiktok(title),
    }

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(fn): key for key, fn in tasks.items()}
        for future in as_completed(futures):
            key = futures[future]
            try:
                result = future.result()
                if result:
                    results[key] = result
            except Exception as e:
                logger.warning("Corroboration %s failed: %s", key, e)

    return results


def store_alert(alert, corroboration=None):
    import json

    from engine.base_detector import DetectedAlert, store_unified_alert

    corr_data = dict(corroboration or {})
    corr_data.pop("spiking_categories", None)

    execute_write(
        """
        INSERT INTO kindle_bsr_alert
            (book_id, category_id, asin, alert_type, spike_type,
             bsr_current, bsr_7d_avg, bsr_30d_avg, bsr_improvement,
             price_current, price_30d_avg, is_likely_promo,
             corroboration, detected_date, status)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s, 'new')
        ON CONFLICT DO NOTHING
        """,
        (
            alert["book_id"],
            alert["category_id"],
            alert["asin"],
            alert["alert_type"],
            alert["spike_type"],
            alert["bsr_current"],
            alert["bsr_7d_avg"],
            alert["bsr_30d_avg"],
            alert["bsr_improvement"],
            alert["price_current"],
            alert["price_30d_avg"],
            alert["is_likely_promo"],
            json.dumps(corr_data),
            alert["detected_date"],
        ),
    )

    store_unified_alert(
        DetectedAlert(
            source="kindle",
            alert_type="bsr_spike",
            subject_type="book",
            subject_title=alert["title"],
            subject_author=alert.get("author"),
            source_ref={
                "book_id": alert["book_id"],
                "category_id": alert["category_id"],
                "asin": alert["asin"],
            },
            spike_metric="bsr",
            current_value=alert["bsr_current"],
            avg_7d=alert["bsr_7d_avg"],
            avg_30d=alert["bsr_30d_avg"],
            improvement=alert["bsr_improvement"],
            details={
                "spike_type": alert["spike_type"],
                "category_name": alert.get("category_name"),
                "price_current": alert.get("price_current"),
                "price_30d_avg": alert.get("price_30d_avg"),
                "is_likely_promo": alert.get("is_likely_promo", False),
                "spiking_categories": alert.get("spiking_categories", []),
            },
            corroboration=corr_data,
            detected_date=alert["detected_date"],
        )
    )


def run_detection(category_id, as_of_date=None, corroborate=True):
    alerts = detect_bsr_spikes_all_subcategories(category_id, as_of_date)
    for alert in alerts:
        corr = {}
        if corroborate and not alert["is_likely_promo"]:
            corr = corroborate_spike(alert["asin"], alert["title"], alert["author"])
            alert["corroboration"] = corr
            logger.info(
                "  Corroboration for %s: %s",
                alert["title"],
                list(corr.keys()) if corr else "none",
            )
        store_alert(alert, corr)
    return alerts
