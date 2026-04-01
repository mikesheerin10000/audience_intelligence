import logging
from datetime import date, timedelta

from rapidfuzz import fuzz
from rapidfuzz import process as fuzz_process

from config.settings import ENSEMBLEDATA_API_TOKEN, SERPAPI_KEY
from db.connection import execute_query
from engine.base_detector import DetectedAlert, store_unified_alert
from engine.book_match import normalize_match_text
from engine.bsr_detector import (
    corroborate_google_trends,
    corroborate_reddit,
    corroborate_wikipedia,
)
from engine.corroboration import (
    corroborate_instagram_for_book,
    corroborate_serpapi_news,
    corroborate_serpapi_organic,
    corroborate_web_intel,
)

logger = logging.getLogger(__name__)

MIN_IMPROVEMENT = 0.5
MIN_VELOCITY_RATIO = 1.5
MIN_POSTS_7D = 2
MATCH_CONFIDENCE_CUTOFF = 0.6
TIKTOK_BOOK_CORROBORATION_SOURCES = (
    "google_trends",
    "serpapi_news",
    "serpapi_organic",
    "wikipedia",
    "reddit",
    "kindle",
    "web_intel",
    "instagram",
)
_EXACT_TITLE_CANDIDATE_LIMIT = 25
_FUZZY_FALLBACK_LIMIT_MULTIPLIER = 5
_FUZZY_TITLE_SCORE_CUTOFF = 85


def _mean(values):
    if not values:
        return 0.0
    return sum(values) / len(values)


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _author_match_score(
    query_author: str | None, candidate_author: str | None
) -> float:
    if not query_author or not candidate_author:
        return 0.0
    return float(
        fuzz.token_set_ratio(
            normalize_match_text(query_author),
            normalize_match_text(candidate_author),
        )
    )


def _rank_kindle_book_match(
    book: dict,
    normalized_title: str,
    author: str | None,
    title_score: float,
    *,
    contains_title: bool = False,
) -> tuple[tuple[float, int, int, float, int], dict]:
    candidate_title = normalize_match_text(book["title"])
    author_score = _author_match_score(author, book.get("author"))
    return (
        (
            author_score,
            int(candidate_title == normalized_title),
            int(contains_title),
            title_score,
            -abs(len(candidate_title) - len(normalized_title)),
        ),
        book,
    )


def _dedupe_ranked_book_matches(
    ranked_matches: list[tuple[tuple[float, int, int, float, int], dict]],
) -> list[dict]:
    best_by_asin: dict[str, tuple[tuple[float, int, int, float, int], dict]] = {}
    for ranked in ranked_matches:
        asin = ranked[1]["asin"]
        current = best_by_asin.get(asin)
        if current is None or ranked[0] > current[0]:
            best_by_asin[asin] = ranked
    ordered = sorted(best_by_asin.values(), key=lambda item: item[0], reverse=True)
    return [payload for _, payload in ordered]


def _best_kindle_book_match(title: str, author: str | None = None) -> dict | None:
    normalized_title = normalize_match_text(title)
    if not normalized_title:
        return None

    ranked_matches: list[tuple[tuple[float, int, int, float, int], dict]] = []

    exact_candidates = execute_query(
        """
        SELECT id, asin, title, author
        FROM kindle_book
        WHERE title ILIKE %s ESCAPE '\\'
        ORDER BY id
        LIMIT %s
        """,
        [f"%{_escape_like(title)}%", _EXACT_TITLE_CANDIDATE_LIMIT],
    )
    if exact_candidates:
        for book in exact_candidates:
            candidate_title = normalize_match_text(book["title"])
            ranked_matches.append(
                _rank_kindle_book_match(
                    book,
                    normalized_title,
                    author,
                    float(fuzz.token_sort_ratio(normalized_title, candidate_title)),
                    contains_title=normalized_title in candidate_title,
                )
            )

    needs_global_fallback = (
        not exact_candidates or len(exact_candidates) >= _EXACT_TITLE_CANDIDATE_LIMIT
    )
    if needs_global_fallback:
        books = execute_query(
            "SELECT id, asin, title, author FROM kindle_book ORDER BY id"
        )
        if books:
            choices = {
                i: normalize_match_text(book["title"]) for i, book in enumerate(books)
            }
            fallback_limit = max(
                len(exact_candidates) * _FUZZY_FALLBACK_LIMIT_MULTIPLIER,
                5,
            )
            fallback_limit = min(fallback_limit, len(books))
            results = fuzz_process.extract(
                normalized_title,
                choices,
                scorer=fuzz.token_set_ratio,
                limit=fallback_limit,
                score_cutoff=_FUZZY_TITLE_SCORE_CUTOFF,
            )
            for _match_title, score, idx in results:
                ranked_matches.append(
                    _rank_kindle_book_match(
                        books[idx],
                        normalized_title,
                        author,
                        float(score),
                        contains_title=normalized_title in choices[idx],
                    )
                )

    matches = _dedupe_ranked_book_matches(ranked_matches)
    return matches[0] if matches else None


def _corroborate_kindle(title, author=None, as_of_date=None):
    if as_of_date is None:
        as_of_date = date.today()
    try:
        book_match = _best_kindle_book_match(title, author)
        if not book_match:
            return None

        book_id = book_match["id"]
        matched_asin = book_match["asin"]
        matched_title = book_match["title"]

        start_date = as_of_date - timedelta(days=30)
        rows = execute_query(
            """
            SELECT snapshot_date, MIN(bsr) as best_bsr
            FROM kindle_ranking
            WHERE book_id = %s
              AND bsr IS NOT NULL
              AND snapshot_date >= %s
              AND snapshot_date <= %s
            GROUP BY snapshot_date
            ORDER BY snapshot_date ASC
            """,
            [book_id, start_date, as_of_date],
        )
        if not rows:
            return None

        bsr_values = [int(r["best_bsr"]) for r in rows]
        if not bsr_values:
            return None

        bsr_current = bsr_values[-1]
        bsr_30d_avg = _mean(bsr_values)
        bsr_7d_avg = _mean(bsr_values[-7:]) if len(bsr_values) >= 7 else None

        if bsr_7d_avg is not None and bsr_30d_avg > 0:
            if bsr_7d_avg < bsr_30d_avg * 0.8:
                trend = "improving"
            elif bsr_7d_avg > bsr_30d_avg * 1.2:
                trend = "declining"
            else:
                trend = "stable"
        else:
            trend = "stable"

        return {
            "asin": matched_asin,
            "matched_title": matched_title,
            "bsr_current": bsr_current,
            "bsr_7d_avg": round(bsr_7d_avg, 1) if bsr_7d_avg is not None else None,
            "bsr_30d_avg": round(bsr_30d_avg, 1),
            "trend": trend,
            "data_points": len(bsr_values),
        }
    except Exception as e:
        logger.warning("Kindle corroboration failed for %s: %s", title, e)
    return None


def _tiktok_book_source_available(source):
    if source in {"google_trends", "serpapi_news", "serpapi_organic"}:
        return bool(SERPAPI_KEY)
    if source == "instagram":
        return bool(ENSEMBLEDATA_API_TOKEN)
    return True


def _passes_tiktok_book_match_quality(data):
    if not data or not isinstance(data, dict):
        return False
    if data.get("ambiguous_match") is True:
        return False
    match_confidence = data.get("match_confidence")
    if match_confidence is None:
        return True
    try:
        return float(match_confidence) >= MATCH_CONFIDENCE_CUTOFF
    except (TypeError, ValueError):
        return False


def _tiktok_book_source_status(source, result):
    if source == "instagram" and isinstance(result, dict):
        raw_status = str(result.get("status") or "")
        if raw_status in {"empty", "unavailable", "error"}:
            return raw_status

    if result is None:
        return "unavailable" if not _tiktok_book_source_available(source) else "empty"

    if not isinstance(result, dict) or not result:
        return "empty"

    if result.get("ambiguous_match") is True:
        return "filtered_ambiguous"

    match_confidence = result.get("match_confidence")
    if match_confidence is not None:
        try:
            if float(match_confidence) < MATCH_CONFIDENCE_CUTOFF:
                return "filtered_low_confidence"
        except (TypeError, ValueError):
            return "filtered_low_confidence"

    if source == "instagram":
        summary = result.get("summary") or {}
        if int(summary.get("sample_post_count") or 0) <= 0:
            return str(result.get("status") or "empty")

    return "matched"


def _build_tiktok_book_corroboration_tasks(
    title, author, as_of_date, include_instagram
):
    tasks = {
        "google_trends": lambda: corroborate_google_trends(title, author),
        "serpapi_news": lambda: corroborate_serpapi_news(title, author),
        "serpapi_organic": lambda: corroborate_serpapi_organic(title, author),
        "wikipedia": lambda: corroborate_wikipedia(title, author),
        "reddit": lambda: corroborate_reddit(title, author),
        "kindle": lambda: _corroborate_kindle(title, author, as_of_date),
        "web_intel": lambda: corroborate_web_intel(title, author),
    }
    if include_instagram:
        tasks["instagram"] = lambda: corroborate_instagram_for_book(None, title, author)
    return tasks


def run_tiktok_book_corroboration(
    title, author, as_of_date=None, include_instagram=False
):
    from concurrent.futures import ThreadPoolExecutor, as_completed

    # Note: google_trends/wikipedia/reddit hit live APIs and are not date-scoped.
    # Kindle queries our DB and respects as_of_date for reproducible backfills.
    tasks = _build_tiktok_book_corroboration_tasks(
        title,
        author,
        as_of_date,
        include_instagram=include_instagram,
    )

    results = {}
    source_statuses = {}
    if not include_instagram:
        source_statuses["instagram"] = {"status": "disabled"}
    with ThreadPoolExecutor(max_workers=len(tasks)) as executor:
        futures = {executor.submit(fn): key for key, fn in tasks.items()}
        for future in as_completed(futures):
            key = futures[future]
            try:
                result = future.result()
                status = _tiktok_book_source_status(key, result)
                source_statuses[key] = {"status": status}
                if status == "matched" and result:
                    results[key] = result
            except Exception as e:
                logger.warning("Corroboration %s failed: %s", key, e)
                source_statuses[key] = {"status": "error"}

    return {
        "corroboration": results or None,
        "source_statuses": source_statuses,
    }


def corroborate_tiktok_book(title, author, as_of_date=None):
    # Keep the automatic alert entry point explicit about Instagram staying off.
    # Manual/detail paths opt in through run_tiktok_book_corroboration(..., include_instagram=True).
    payload = run_tiktok_book_corroboration(
        title,
        author,
        as_of_date,
        include_instagram=False,
    )
    return payload["corroboration"] or {}


def _bulk_daily_activity(as_of_date, days=90):
    start_date = as_of_date - timedelta(days=days)
    rows = execute_query(
        """
        SELECT book_title, post_date as snapshot_date,
               COUNT(*) as post_count,
               SUM(play_count) as total_views,
               AVG(play_count) as avg_views,
               AVG(digg_count) as avg_likes
        FROM tiktok_post
        WHERE book_title IS NOT NULL
          AND post_date BETWEEN %s AND %s
        GROUP BY book_title, post_date
        ORDER BY book_title, post_date ASC
        """,
        (start_date, as_of_date),
    )
    by_title: dict[str, list] = {}
    for r in rows:
        by_title.setdefault(r["book_title"], []).append(r)
    return by_title


def _bulk_books_and_groups():
    books = execute_query(
        """
        SELECT book_title, MAX(book_author) AS book_author
        FROM tiktok_book_mention
        GROUP BY book_title
        """
    )
    group_rows = execute_query(
        """
        SELECT DISTINCT bm.book_title, g.id, g.name
        FROM tiktok_book_mention bm
        JOIN tiktok_hashtag_group g ON g.id = bm.group_id
        ORDER BY bm.book_title ASC, g.id ASC
        """
    )
    group_map: dict[str, list[dict]] = {}
    for r in group_rows:
        group_map.setdefault(r["book_title"], []).append(
            {"id": r["id"], "name": r["name"]}
        )
    return books, group_map


def detect_spiking_books(as_of_date=None, store_alerts=False):
    if as_of_date is None:
        as_of_date = date.today()

    books, group_map = _bulk_books_and_groups()

    activity_map = _bulk_daily_activity(as_of_date)

    spiking = []

    for book in books:
        title = book["book_title"]
        history = activity_map.get(title, [])
        if len(history) < 3:
            continue

        for metric in ["post_count", "total_views"]:
            values_7d = [
                float(r[metric])
                for r in history
                if r["snapshot_date"] >= as_of_date - timedelta(days=7)
                and r[metric] is not None
            ]
            values_30d = [
                float(r[metric])
                for r in history
                if r["snapshot_date"] >= as_of_date - timedelta(days=30)
                and r[metric] is not None
            ]

            if not values_7d or not values_30d:
                continue

            if metric == "post_count" and sum(values_7d) < MIN_POSTS_7D:
                continue

            avg_7d = _mean(values_7d)
            avg_30d = _mean(values_30d)

            if avg_30d <= 0:
                continue

            improvement = (avg_7d - avg_30d) / avg_30d

            if improvement < MIN_IMPROVEMENT:
                continue

            velocity_ratio = avg_7d / avg_30d
            if velocity_ratio < MIN_VELOCITY_RATIO:
                continue

            groups = group_map.get(title, [])
            group_names = [g["name"] for g in groups]
            group_ids = [g["id"] for g in groups]

            spike_result = {
                "book_title": title,
                "book_author": book["book_author"],
                "spike_metric": metric,
                "current_value": round(values_7d[-1] if values_7d else avg_7d, 2),
                "avg_7d": round(avg_7d, 2),
                "avg_30d": round(avg_30d, 2),
                "improvement": round(improvement, 4),
                "velocity_ratio": round(velocity_ratio, 2),
                "group_names": group_names,
                "group_ids": group_ids,
                "detected_date": as_of_date.isoformat(),
            }
            spiking.append(spike_result)

            if store_alerts:
                try:
                    corr = corroborate_tiktok_book(
                        title, book["book_author"], as_of_date
                    )
                    store_unified_alert(
                        DetectedAlert(
                            source="tiktok_book",
                            alert_type="book_mention_spike",
                            subject_type="book",
                            subject_title=title,
                            subject_author=book["book_author"],
                            source_ref={"book_title": title, "group_ids": group_ids},
                            spike_metric=metric,
                            current_value=spike_result["current_value"],
                            avg_7d=spike_result["avg_7d"],
                            avg_30d=spike_result["avg_30d"],
                            improvement=spike_result["improvement"],
                            details={
                                "velocity_ratio": spike_result["velocity_ratio"],
                                "group_names": group_names,
                            },
                            corroboration=corr,
                            detected_date=as_of_date,
                        )
                    )
                except Exception as e:
                    logger.warning(
                        "Failed to write unified alert for book %s: %s", title, e
                    )

            break

    spiking.sort(key=lambda x: x["improvement"], reverse=True)
    return spiking
