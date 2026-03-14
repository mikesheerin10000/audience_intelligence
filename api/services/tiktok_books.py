from __future__ import annotations

from fastapi import HTTPException
from rapidfuzz import fuzz
from rapidfuzz import process as fuzz_process

from api.helpers import _safe_query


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


def _fuzzy_kindle_matches(title: str, limit: int = 5) -> list[dict]:
    books = _safe_query("SELECT id, asin, title, author FROM kindle_book ORDER BY id")
    if not books:
        return []
    choices = {i: b["title"] for i, b in enumerate(books)}
    results = fuzz_process.extract(
        title, choices, scorer=fuzz.token_sort_ratio, limit=limit, score_cutoff=50
    )
    matches = []
    for match_title, score, idx in results:
        b = books[idx]
        matches.append(
            {
                "id": b["id"],
                "asin": b["asin"],
                "title": b["title"],
                "author": b["author"],
                "score": round(score, 1),
            }
        )
    return matches
