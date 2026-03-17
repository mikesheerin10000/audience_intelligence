from __future__ import annotations

import logging
import re

from fastapi import HTTPException
from rapidfuzz import fuzz
from rapidfuzz import process as fuzz_process

from api.helpers import _safe_query, escape_like
from api.services.keepa_search import search_keepa_books

_EXACT_TITLE_CANDIDATE_LIMIT = 25
_FUZZY_FALLBACK_LIMIT_MULTIPLIER = 5
_FUZZY_TITLE_SCORE_CUTOFF = 85

logger = logging.getLogger(__name__)


def _normalize_match_text(value: str | None) -> str:
    tokens = re.findall(r"[^\W_]+", (value or "").casefold(), flags=re.UNICODE)
    return " ".join(tokens)


def _author_match_score(
    query_author: str | None, candidate_author: str | None
) -> float:
    if not query_author or not candidate_author:
        return 0.0
    return float(
        fuzz.token_set_ratio(
            _normalize_match_text(query_author),
            _normalize_match_text(candidate_author),
        )
    )


def _kindle_match_payload(
    book: dict,
    title_score: float,
    author_score: float = 0.0,
) -> dict:
    overall_score = title_score
    if author_score > 0:
        overall_score = min(100.0, (title_score * 0.45) + (author_score * 0.55))
    return {
        "id": book["id"],
        "asin": book["asin"],
        "title": book["title"],
        "author": book["author"],
        "score": round(overall_score, 1),
    }


def _rank_kindle_match(
    book: dict,
    normalized_title: str,
    author: str | None,
    title_score: float,
    contains_title: bool = False,
) -> tuple[tuple[float, int, int, float, int], dict]:
    candidate_title = _normalize_match_text(book["title"])
    author_score = _author_match_score(author, book.get("author"))
    return (
        (
            author_score,
            int(candidate_title == normalized_title),
            int(contains_title),
            title_score,
            -abs(len(candidate_title) - len(normalized_title)),
        ),
        _kindle_match_payload(book, title_score, author_score),
    )


def _dedupe_ranked_matches(
    ranked_matches: list[tuple[tuple[float, int, int, float, int], dict]], limit: int
) -> list[dict]:
    best_by_asin: dict[str, tuple[tuple[float, int, int, float, int], dict]] = {}
    for ranked in ranked_matches:
        asin = ranked[1]["asin"]
        current = best_by_asin.get(asin)
        if current is None or ranked[0] > current[0]:
            best_by_asin[asin] = ranked

    ordered = sorted(best_by_asin.values(), key=lambda item: item[0], reverse=True)
    return [payload for _, payload in ordered[:limit]]


def _keepa_kindle_matches(
    title: str, author: str | None = None, limit: int = 5
) -> list[dict]:
    queries = []
    if title and author:
        queries.append(f"{title} {author}")
    if title:
        queries.append(title)

    seen_queries: set[str] = set()
    synthetic_id = -1
    weak_matches: list[dict] = []
    for query in queries:
        normalized_query = query.strip()
        if not normalized_query or normalized_query in seen_queries:
            continue
        seen_queries.add(normalized_query)
        try:
            response = search_keepa_books(normalized_query, limit=limit)
        except HTTPException:
            logger.warning(
                "Keepa fallback unavailable for TikTok book query=%r",
                normalized_query,
                exc_info=True,
            )
            return []

        items = response.get("items") if isinstance(response, dict) else None
        if not isinstance(items, list) or not items:
            continue
        meta = response.get("meta") if isinstance(response, dict) else None
        used_ranked_fallback = bool(
            meta.get("used_ranked_fallback") if isinstance(meta, dict) else False
        )

        matches = []
        for item in items[:limit]:
            if not isinstance(item, dict) or not item.get("asin"):
                continue
            raw_score = float(item.get("score") or 0)
            matches.append(
                {
                    "id": synthetic_id,
                    "asin": item["asin"],
                    "title": item.get("title"),
                    "author": item.get("author"),
                    "score": round(max(0.0, min(100.0, raw_score)), 1),
                }
            )
            synthetic_id -= 1
        if matches and used_ranked_fallback and not weak_matches:
            weak_matches = matches
            continue
        if matches:
            return matches

    return weak_matches


def _enrich_alert_status(
    rows: list[dict], title_key: str = "book_title", source: str = "tiktok_book"
):
    if not rows:
        return
    titles = [r[title_key] for r in rows]
    placeholders = ", ".join(["%s"] * len(titles))
    alert_rows = _safe_query(
        f"""
        SELECT subject_title, status, topic_id
        FROM discovery_alert
        WHERE source = %s
          AND subject_title IN ({placeholders})
        ORDER BY detected_date DESC
        """,
        [source] + titles,
    )
    alert_map: dict = {}
    for r in alert_rows or []:
        title = r["subject_title"]
        if title not in alert_map:
            alert_map[title] = {
                "alert_status": r["status"],
                "topic_id": r.get("topic_id"),
            }

    topic_ids = set()
    for r in rows:
        info = alert_map.get(r[title_key], {})
        r["alert_status"] = info.get("alert_status")
        if not r.get("topic_id"):
            r["topic_id"] = info.get("topic_id")
        if r.get("topic_id"):
            topic_ids.add(r["topic_id"])

    watchlist_active: dict[int, bool] = {}
    if topic_ids:
        tid_list = list(topic_ids)
        tid_ph = ", ".join(["%s"] * len(tid_list))
        try:
            wl_rows = _safe_query(
                f"SELECT topic_id, is_active FROM topic_watchlist WHERE topic_id IN ({tid_ph})",
                tid_list,
            )
            for wr in wl_rows or []:
                watchlist_active[wr["topic_id"]] = bool(wr["is_active"])
        except HTTPException as exc:
            if "topic_watchlist" not in str(exc.detail):
                raise

    for r in rows:
        tid = r.get("topic_id")
        r["watchlist_active"] = watchlist_active.get(tid, False) if tid else False


def _fuzzy_kindle_matches(
    title: str, author: str | None = None, limit: int = 5
) -> list[dict]:
    normalized_title = _normalize_match_text(title)
    if not normalized_title:
        return []

    ranked_matches: list[tuple[tuple[float, int, int, float, int], dict]] = []
    exact_candidates = _safe_query(
        """
        SELECT id, asin, title, author
        FROM kindle_book
        WHERE title ILIKE %s ESCAPE '\\'
        ORDER BY id
        LIMIT %s
        """,
        [f"%{escape_like(title)}%", _EXACT_TITLE_CANDIDATE_LIMIT],
    )
    if exact_candidates:
        for book in exact_candidates:
            candidate_title = _normalize_match_text(book["title"])
            ranked_matches.append(
                _rank_kindle_match(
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
        books = _safe_query(
            "SELECT id, asin, title, author FROM kindle_book ORDER BY id"
        )
        if books:
            choices = {
                i: _normalize_match_text(b["title"]) for i, b in enumerate(books)
            }
            fallback_limit = max(limit * _FUZZY_FALLBACK_LIMIT_MULTIPLIER, limit)
            if (
                exact_candidates
                and len(exact_candidates) >= _EXACT_TITLE_CANDIDATE_LIMIT
            ):
                fallback_limit = len(books)
            results = fuzz_process.extract(
                normalized_title,
                choices,
                scorer=fuzz.token_set_ratio,
                limit=fallback_limit,
                score_cutoff=_FUZZY_TITLE_SCORE_CUTOFF,
            )
            for _match_title, score, idx in results:
                ranked_matches.append(
                    _rank_kindle_match(
                        books[idx],
                        normalized_title,
                        author,
                        float(score),
                        contains_title=normalized_title in choices[idx],
                    )
                )

    matches = _dedupe_ranked_matches(ranked_matches, limit)
    if matches:
        return matches

    return _keepa_kindle_matches(title, author=author, limit=limit)
