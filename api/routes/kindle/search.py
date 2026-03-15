from __future__ import annotations

import re

from fastapi import HTTPException, Query

from api.helpers import _safe_query, escape_like
from api.services.kindle_categories import _keepa_json

from .router import router


def _extract_keepa_asins(payload: dict[str, object]) -> list[str]:
    candidates: list[str] = []

    def collect(raw: object) -> None:
        if isinstance(raw, list):
            for value in raw:
                if isinstance(value, str) and value:
                    candidates.append(value)
                elif isinstance(value, dict):
                    asin_value = value.get("asin")
                    if isinstance(asin_value, str) and asin_value:
                        candidates.append(asin_value)

    collect(payload.get("asinList"))
    collect(payload.get("asin_list"))

    for key in ("searchResult", "result", "data"):
        nested = payload.get(key)
        if isinstance(nested, dict):
            collect(nested.get("asinList"))
            collect(nested.get("asin_list"))
            collect(nested.get("items"))

    collect(payload.get("products"))
    collect(payload.get("items"))
    return candidates


_SEARCH_STOP_WORDS = {
    "a",
    "an",
    "and",
    "book",
    "edition",
    "for",
    "in",
    "of",
    "on",
    "series",
    "set",
    "the",
    "to",
    "vol",
    "volume",
}


def _tokenize_query(text: str) -> list[str]:
    raw_tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    filtered = [t for t in raw_tokens if t not in _SEARCH_STOP_WORDS and len(t) >= 2]
    return filtered or raw_tokens


def _keepa_relevance(
    query_tokens: list[str], phrase: str, title: str | None, author: str | None
) -> tuple[int, int, bool]:
    title_text = (title or "").lower()
    author_text = (author or "").lower()
    haystack = f"{title_text} {author_text}".strip()
    if not haystack:
        return (0, 0, False)

    matched = sum(1 for token in query_tokens if token and token in haystack)
    strong_phrase_match = bool(phrase and (phrase in title_text or phrase in haystack))

    score = matched * 20
    if query_tokens:
        coverage = matched / len(query_tokens)
        score += int(coverage * 40)

    if strong_phrase_match:
        score += 80
    if phrase and title_text.startswith(phrase):
        score += 15
    if query_tokens and all(token in title_text for token in query_tokens):
        score += 25

    return (score, matched, strong_phrase_match)


@router.get("/api/kindle/search")
def kindle_search(
    q: str = Query("", min_length=1),
    limit: int = Query(20, ge=1, le=100),
):
    term = f"%{escape_like(q)}%"
    kindle_rows = _safe_query(
        """
        SELECT
            kb.id AS book_id,
            kb.asin,
            kb.title,
            kb.author,
            kb.kindle_unlimited,
            la.id AS alert_id,
            la.status AS alert_status,
            la.detected_date,
            la.bsr_current,
            la.bsr_improvement,
            la.topic_id AS alert_topic_id,
            tw.is_active AS watchlist_active
        FROM kindle_book kb
        LEFT JOIN (
            SELECT DISTINCT ON (source_ref->>'asin')
                   id, status, detected_date,
                   current_value AS bsr_current,
                   improvement AS bsr_improvement,
                   topic_id,
                   source_ref->>'asin' AS asin
            FROM discovery_alert
            WHERE source = 'kindle'
            ORDER BY source_ref->>'asin', detected_date DESC
        ) la ON la.asin = kb.asin
        LEFT JOIN topic_watchlist tw
            ON tw.topic_id = la.topic_id AND la.topic_id IS NOT NULL
        WHERE kb.title ILIKE %s ESCAPE '\\'
           OR kb.author ILIKE %s ESCAPE '\\'
           OR kb.asin ILIKE %s ESCAPE '\\'
        ORDER BY la.detected_date DESC NULLS LAST, kb.title ASC
        LIMIT %s
        """,
        [term, term, term, limit],
    )

    results = []
    seen_titles: set[str] = set()
    for row in kindle_rows:
        topic_id = row.get("alert_topic_id")
        results.append(
            {
                "book_id": row["book_id"],
                "asin": row["asin"],
                "title": row["title"],
                "author": row["author"],
                "kindle_unlimited": row["kindle_unlimited"],
                "alert_id": row["alert_id"],
                "alert_status": row["alert_status"],
                "detected_date": row.get("detected_date"),
                "bsr_current": row.get("bsr_current"),
                "bsr_improvement": row.get("bsr_improvement"),
                "topic_id": topic_id,
                "watchlist_active": row.get("watchlist_active"),
                "source": "kindle",
                "total_views": None,
                "post_count": None,
            }
        )
        seen_titles.add(row["title"].lower())

    remaining = limit - len(results)
    if remaining > 0:
        tiktok_rows = _safe_query(
            """
            SELECT book_title, book_author, post_count, total_views, topic_id
            FROM tiktok_book_mention
            WHERE book_title ILIKE %s ESCAPE '\\'
               OR book_author ILIKE %s ESCAPE '\\'
            ORDER BY total_views DESC
            LIMIT %s
            """,
            [term, term, remaining],
        )
        tt_topic_ids = [
            row["topic_id"] for row in tiktok_rows if row.get("topic_id") is not None
        ]
        watchlist_lookup: dict[int, bool] = {}
        if tt_topic_ids:
            tw_rows = _safe_query(
                "SELECT topic_id, is_active FROM topic_watchlist WHERE topic_id = ANY(%s)",
                [tt_topic_ids],
            )
            watchlist_lookup = {row["topic_id"]: row["is_active"] for row in tw_rows}

        for row in tiktok_rows:
            if row["book_title"].lower() in seen_titles:
                continue
            tt_topic = row.get("topic_id")
            tw_active = watchlist_lookup.get(tt_topic) if tt_topic else None
            results.append(
                {
                    "book_id": None,
                    "asin": None,
                    "title": row["book_title"],
                    "author": row.get("book_author"),
                    "kindle_unlimited": None,
                    "alert_id": None,
                    "alert_status": None,
                    "detected_date": None,
                    "bsr_current": None,
                    "bsr_improvement": None,
                    "topic_id": tt_topic,
                    "watchlist_active": tw_active,
                    "source": "tiktok",
                    "total_views": row.get("total_views"),
                    "post_count": row.get("post_count"),
                }
            )

    return {"items": results}


@router.get("/api/kindle/search-keepa")
def kindle_search_keepa(
    q: str = Query(..., min_length=2),
    limit: int = Query(10, ge=1, le=50),
):
    from config.settings import KEEPA_API_KEY

    if not KEEPA_API_KEY:
        raise HTTPException(status_code=503, detail="KEEPA_API_KEY not configured")

    base_search_params = {
        "key": KEEPA_API_KEY,
        "domain": 1,
        "type": "product",
        "page": 0,
        "perPage": limit,
    }
    attempts = [
        {"term": q},
        {"term": q, "category": "133140"},
        {"term": f'"{q}"', "category": "133140"},
    ]

    asin_list: list[str] = []
    last_search_data: dict[str, object] = {}
    for attempt in attempts:
        params = {**base_search_params, **attempt}
        search_data = _keepa_json("search", params, timeout=30)
        last_search_data = search_data
        extracted = _extract_keepa_asins(search_data)
        if extracted:
            asin_list = extracted
            break

    asin_list = [asin for asin in asin_list if asin][:limit]
    asin_list = list(dict.fromkeys(asin_list))
    tokens_left = last_search_data.get("tokensLeft")
    refill_in = last_search_data.get("refillIn")

    if (
        not asin_list
        and isinstance(tokens_left, (int, float))
        and int(tokens_left) <= 0
    ):
        raise HTTPException(
            status_code=429,
            detail=f"Keepa tokens exhausted. Refill in {refill_in} minutes.",
        )
    if not asin_list:
        return {
            "items": [],
            "meta": {
                "tokens_left": tokens_left,
                "refill_in": refill_in,
                "reason": "No matching products from Keepa search",
            },
        }

    product_data = _keepa_json(
        "product",
        {
            "key": KEEPA_API_KEY,
            "domain": 1,
            "asin": ",".join(asin_list),
            "history": 0,
            "rating": 0,
        },
        timeout=30,
    )
    products = product_data.get("products", [])
    if not isinstance(products, list):
        products = []

    query_tokens = _tokenize_query(q)
    query_phrase = " ".join(query_tokens).strip()
    min_match_count = 1 if len(query_tokens) <= 2 else max(2, len(query_tokens) // 2)

    ranked_items = []
    for product in products:
        if not isinstance(product, dict):
            continue

        title = product.get("title")
        author = product.get("author")
        score, matched_count, strong_match = _keepa_relevance(
            query_tokens,
            query_phrase,
            str(title) if title is not None else None,
            str(author) if author is not None else None,
        )

        images_csv = product.get("imagesCSV", "")
        image_url = None
        if images_csv:
            first_img = images_csv.split(",")[0]
            image_url = f"https://images-na.ssl-images-amazon.com/images/I/{first_img}"
        ranked_items.append(
            {
                "asin": product.get("asin"),
                "title": title,
                "author": author,
                "image_url": image_url,
                "_score": score,
                "_matched": matched_count,
                "_strong": strong_match,
            }
        )

    filtered = [
        item
        for item in ranked_items
        if item["_strong"] or item["_matched"] >= min_match_count
    ]
    candidates = filtered if filtered else ranked_items
    candidates.sort(
        key=lambda item: (
            int(item["_score"]),
            int(item["_matched"]),
            len(str(item.get("title") or "")) * -1,
        ),
        reverse=True,
    )

    items = [
        {
            "asin": item.get("asin"),
            "title": item.get("title"),
            "author": item.get("author"),
            "image_url": item.get("image_url"),
        }
        for item in candidates[:limit]
    ]

    return {
        "items": items,
        "meta": {
            "tokens_left": product_data.get("tokensLeft", tokens_left),
            "refill_in": product_data.get("refillIn", refill_in),
            "candidate_count": len(ranked_items),
            "filtered_out": max(0, len(ranked_items) - len(candidates)),
        },
    }
