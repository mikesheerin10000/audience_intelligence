from __future__ import annotations

import re

from fastapi import HTTPException
from rapidfuzz import fuzz
from rapidfuzz import process as fuzz_process

from api.helpers import _safe_query, escape_like

_EXACT_TITLE_CANDIDATE_LIMIT = 25
_FUZZY_FALLBACK_LIMIT_MULTIPLIER = 5
_FUZZY_TITLE_SCORE_CUTOFF = 85


def _normalize_match_text(value: str | None) -> str:
    tokens = re.findall(r"[a-z0-9]+", (value or "").lower())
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
        overall_score = min(100.0, (title_score * 0.7) + (author_score * 0.3))
    return {
        "id": book["id"],
        "asin": book["asin"],
        "title": book["title"],
        "author": book["author"],
        "score": round(overall_score, 1),
    }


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
        ranked_candidates: list[tuple[tuple[float, float, int, int], dict]] = []
        for book in exact_candidates:
            candidate_title = _normalize_match_text(book["title"])
            title_score = float(fuzz.token_set_ratio(normalized_title, candidate_title))
            author_score = _author_match_score(author, book.get("author"))
            ranked_candidates.append(
                (
                    (
                        author_score,
                        title_score,
                        int(candidate_title == normalized_title),
                        -abs(len(candidate_title) - len(normalized_title)),
                    ),
                    _kindle_match_payload(book, title_score, author_score),
                )
            )

        ranked_candidates.sort(key=lambda item: item[0], reverse=True)
        return [payload for _, payload in ranked_candidates[:limit]]

    books = _safe_query("SELECT id, asin, title, author FROM kindle_book ORDER BY id")
    if not books:
        return []

    choices = {i: _normalize_match_text(b["title"]) for i, b in enumerate(books)}
    results = fuzz_process.extract(
        normalized_title,
        choices,
        scorer=fuzz.token_set_ratio,
        limit=max(limit * _FUZZY_FALLBACK_LIMIT_MULTIPLIER, limit),
        score_cutoff=_FUZZY_TITLE_SCORE_CUTOFF,
    )
    matches: list[tuple[tuple[float, float], dict]] = []
    seen_asins: set[str] = set()
    for _match_title, score, idx in results:
        b = books[idx]
        if b["asin"] in seen_asins:
            continue
        author_score = _author_match_score(author, b.get("author"))
        matches.append(
            (
                (author_score, float(score)),
                _kindle_match_payload(b, float(score), author_score),
            )
        )
        seen_asins.add(b["asin"])

    matches.sort(key=lambda item: item[0], reverse=True)
    return [payload for _, payload in matches[:limit]]
