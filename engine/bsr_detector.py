from copy import deepcopy
import json
import logging
import re
from datetime import date, datetime, timedelta, timezone

import requests

from config.settings import ENSEMBLEDATA_API_TOKEN, OPENROUTER_API_KEY, SERPAPI_KEY
from db.connection import execute_query, execute_write

logger = logging.getLogger(__name__)

MIN_BSR_IMPROVEMENT = 0.5
MIN_VELOCITY_RATIO = 1.5
PROMO_PRICE_DROP_THRESHOLD = 0.3
PROMO_PRICE_FLOOR = 1.00
MAX_INSTAGRAM_HASHTAGS = 6
MAX_INSTAGRAM_TOP_POSTS = 3
INSTAGRAM_REFRESH_COOLDOWN = timedelta(minutes=15)
_GENERIC_INSTAGRAM_HASHTAGS = {
    "bookstagram",
    "books",
    "book",
    "booklover",
    "booklovers",
    "bookrecommendations",
    "bookrecommendation",
    "bookrecs",
    "bookcommunity",
    "kindlereads",
    "kindlebooks",
    "romancebooks",
    "readersofinstagram",
}
_INSTAGRAM_HASHTAG_PROMPT = """\
You generate Instagram hashtags for one exact book.

Rules:
- Return JSON only: {"hashtags": ["tag1", "tag2", "tag3"]}
- Provide 3 to 6 hashtags maximum.
- Use only book-specific hashtags tied to the exact title, author, or series.
- Reject broad genre or reading-community hashtags such as bookstagram, books, romancebooks, fantasybooks, kindlereads.
- Do not include the # symbol.
- Prefer precision over recall.
"""


def _sanitize_instagram_hashtags(tags):
    cleaned = []
    seen = set()
    for raw in tags or []:
        tag = str(raw or "").strip().lstrip("#").lower()
        if not tag or tag in _GENERIC_INSTAGRAM_HASHTAGS or tag in seen:
            continue
        seen.add(tag)
        cleaned.append(tag)
        if len(cleaned) >= MAX_INSTAGRAM_HASHTAGS:
            break
    return cleaned


def _instagram_utcnow():
    return datetime.now(timezone.utc)


def _build_instagram_corroboration_payload(
    generated_hashtags, hashtag_results, refreshed_at
):
    matched_hashtags = []
    all_posts = []
    creators = set()

    for result in hashtag_results or []:
        hashtag = str(result.get("hashtag") or "").strip().lstrip("#").lower()
        posts = result.get("sample_posts") or []
        media_count = int(result.get("media_count") or 0)
        if hashtag:
            matched_hashtags.append(
                {
                    "hashtag": hashtag,
                    "media_count": media_count,
                    "sample_post_count": len(posts),
                }
            )
        for post in posts:
            all_posts.append(dict(post))
            author = str(post.get("author") or "").strip()
            if author:
                creators.add(author)

    all_posts.sort(key=lambda post: int(post.get("likes") or 0), reverse=True)
    total_likes = sum(int(post.get("likes") or 0) for post in all_posts)
    total_comments = sum(int(post.get("comments") or 0) for post in all_posts)

    status = "ready" if matched_hashtags or all_posts else "empty"
    return {
        "status": status,
        "generated_hashtags": list(generated_hashtags or []),
        "matched_hashtags": matched_hashtags,
        "summary": {
            "sample_post_count": len(all_posts),
            "total_likes": total_likes,
            "total_comments": total_comments,
            "unique_creators": len(creators),
        },
        "top_posts": all_posts[:MAX_INSTAGRAM_TOP_POSTS],
        "refreshed_at": refreshed_at,
        "source_api": "ensembledata_instagram_search",
    }


def _extract_json_object(text):
    cleaned = text.strip()
    if "```" in cleaned:
        match = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, re.DOTALL)
        if match:
            cleaned = match.group(1).strip()
    if not cleaned.startswith("{"):
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            cleaned = match.group(0)
    return json.loads(cleaned)


def _parse_instagram_refreshed_at(payload):
    if not isinstance(payload, dict):
        return None
    raw = payload.get("refreshed_at")
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _reuse_recent_instagram_payload(existing_instagram):
    refreshed_at = _parse_instagram_refreshed_at(existing_instagram)
    if refreshed_at is None:
        return None
    age = _instagram_utcnow() - refreshed_at
    if age <= INSTAGRAM_REFRESH_COOLDOWN:
        return deepcopy(existing_instagram)
    return None


def _generate_instagram_hashtags(title, author):
    if not OPENROUTER_API_KEY or not title:
        return []

    from openai import OpenAI

    client = OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=OPENROUTER_API_KEY,
    )
    user_msg = f"Title: {title}\nAuthor: {author or ''}\n"
    response = client.chat.completions.create(
        model="anthropic/claude-sonnet-4",
        max_tokens=256,
        messages=[
            {"role": "system", "content": _INSTAGRAM_HASHTAG_PROMPT},
            {"role": "user", "content": user_msg},
        ],
    )
    text = response.choices[0].message.content.strip()
    parsed = _extract_json_object(text)
    return _sanitize_instagram_hashtags(parsed.get("hashtags") or [])


def _fetch_instagram_hashtag_signal(hashtag):
    if not ENSEMBLEDATA_API_TOKEN or not hashtag:
        return None

    from sources.instagram import (
        _extract_hashtag_metrics,
        _sample_posts_from_search,
        fetch_hashtag_recent_posts,
        get_top_posts,
    )

    search_results = fetch_hashtag_recent_posts(hashtag)
    hashtag_meta = _extract_hashtag_metrics(hashtag, search_results) or {}
    sampled_posts = _sample_posts_from_search(search_results, max_users=2, depth=1)
    return {
        "hashtag": hashtag,
        "media_count": int(hashtag_meta.get("media_count") or 0),
        "sample_posts": get_top_posts(sampled_posts, n=MAX_INSTAGRAM_TOP_POSTS),
    }


def _corroborate_instagram(title, author):
    refreshed_at = _instagram_utcnow().isoformat()
    if not OPENROUTER_API_KEY or not ENSEMBLEDATA_API_TOKEN:
        payload = _build_instagram_corroboration_payload([], [], refreshed_at)
        payload["status"] = "unavailable"
        return payload

    try:
        hashtags = _generate_instagram_hashtags(title, author)
        results = []
        for hashtag in hashtags:
            signal = _fetch_instagram_hashtag_signal(hashtag)
            if signal:
                results.append(signal)
        return _build_instagram_corroboration_payload(hashtags, results, refreshed_at)
    except Exception as e:
        logger.warning("Instagram corroboration failed for %s: %s", title, e)
        payload = _build_instagram_corroboration_payload([], [], refreshed_at)
        payload["status"] = "error"
        payload["error"] = "instagram_corroboration_failed"
        return payload


def corroborate_instagram_for_book(
    asin, title, author, force=False, existing_instagram=None
):
    del asin  # Reserved for future persistence/caching hooks.
    if not force:
        reusable = _reuse_recent_instagram_payload(existing_instagram)
        if reusable is not None:
            return reusable
    return _corroborate_instagram(title, author)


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


def corroborate_google_trends(title, author):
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


def corroborate_wikipedia(title):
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


def corroborate_reddit(title):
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
            bucket_posts_by_date,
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
        posts_by_date = bucket_posts_by_date(posts)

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
        "google_trends": lambda: corroborate_google_trends(title, author),
        "wikipedia": lambda: corroborate_wikipedia(title),
        "reddit": lambda: corroborate_reddit(title),
        "tiktok": lambda: _corroborate_tiktok(title),
        "instagram": lambda: corroborate_instagram_for_book(asin, title, author),
    }

    with ThreadPoolExecutor(max_workers=len(tasks)) as executor:
        futures = {executor.submit(fn): key for key, fn in tasks.items()}
        for future in as_completed(futures):
            key = futures[future]
            try:
                result = future.result()
                if key == "instagram" and isinstance(result, dict):
                    if result.get("status") == "error":
                        continue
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
