from __future__ import annotations

import re

from fastapi import HTTPException

from api.services.kindle_categories import _keepa_json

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


def _tokenize_query(text: str) -> list[str]:
    raw_tokens = re.findall(r"[^\W_]+", (text or "").casefold(), flags=re.UNICODE)
    filtered = [t for t in raw_tokens if t not in _SEARCH_STOP_WORDS and len(t) >= 2]
    return filtered or raw_tokens


def _keepa_relevance(
    query_tokens: list[str], phrase: str, title: str | None, author: str | None
) -> tuple[int, int, bool]:
    title_text = (title or "").casefold()
    author_text = (author or "").casefold()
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


def search_keepa_books(q: str, limit: int = 10) -> dict[str, object]:
    from config.settings import KEEPA_API_KEY

    term = (q or "").strip()
    if len(term) < 2:
        return {
            "items": [],
            "meta": {
                "reason": "Query too short for Keepa search",
            },
        }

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
        {"term": term},
        {"term": term, "category": "133140"},
        {"term": f'"{term}"', "category": "133140"},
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

    query_tokens = _tokenize_query(term)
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
                "score": score,
                "_matched": matched_count,
                "_strong": strong_match,
            }
        )

    filtered = [
        item
        for item in ranked_items
        if item["_strong"] or item["_matched"] >= min_match_count
    ]
    used_ranked_fallback = not filtered and bool(ranked_items)
    candidates = filtered if filtered else ranked_items
    candidates.sort(
        key=lambda item: (
            int(item["score"]),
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
            "score": item.get("score"),
        }
        for item in candidates[:limit]
    ]

    return {
        "items": items,
        "meta": {
            "tokens_left": product_data.get("tokensLeft", tokens_left),
            "refill_in": product_data.get("refillIn", refill_in),
            "candidate_count": len(ranked_items),
            "preferred_match_count": len(filtered),
            "filtered_out": max(0, len(ranked_items) - len(candidates)),
            "used_ranked_fallback": used_ranked_fallback,
        },
    }
