from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import requests
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from api.helpers import _safe_query, _safe_write

logger = logging.getLogger(__name__)

router = APIRouter()

__all__ = [
    "router",
    "_normalize_book_categories",
    "_build_book_summary",
    "_get_keepa_category_context",
]

KEEPA_API_BASE = "https://api.keepa.com"
CORROBORATION_CACHE_TTL = timedelta(hours=6)
MAX_CORROBORATION_CACHE_ITEMS = 500
_corroboration_cache: dict[str, tuple[datetime, dict[str, object]]] = {}
_corroboration_cache_lock = threading.Lock()
# Short TTL bounds staleness for category changes created outside this module.
KINDLE_CATEGORIES_CACHE_TTL_SECONDS = int(
    os.getenv("KINDLE_CATEGORIES_CACHE_TTL_SECONDS", "60")
)
_kindle_categories_cache_lock = threading.Lock()
_kindle_categories_cache: tuple[datetime, tuple[dict[str, object], ...]] | None = None
KEEPA_CATEGORY_CONTEXT_CACHE_TTL = timedelta(hours=24)
MAX_KEEPA_CATEGORY_CONTEXT_ITEMS = 2000
KEEPA_CATEGORY_CONTEXT_MAX_LINEAGE_DEPTH = 6
KEEPA_CATEGORY_CONTEXT_REQUEST_TIMEOUT_SECONDS = float(
    os.getenv("KEEPA_CATEGORY_CONTEXT_REQUEST_TIMEOUT_SECONDS", "5")
)
KEEPA_CATEGORY_CONTEXT_TOTAL_TIMEOUT_SECONDS = float(
    os.getenv("KEEPA_CATEGORY_CONTEXT_TOTAL_TIMEOUT_SECONDS", "8")
)
_keepa_category_context_cache: dict[str, tuple[datetime, dict[str, object]]] = {}
_keepa_category_context_cache_lock = threading.Lock()
_NOISY_CATEGORY_NAMES = {"custom stores", "self service", "whispersync for voice"}
_SYSTEM_CATEGORY_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f-]{20,}_[0-9]+$", re.IGNORECASE)
_ROOT_CATEGORY_NAMES = {"kindle store", "categories", "books", "subjects"}
CATEGORY_CLEANUP_NOTE = (
    "Amazon/Keepa sometimes returns overlapping or raw category nodes. "
    "We clean those up here so you see the clearest category view."
)
_category_context_monotonic = time.monotonic


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _get_cached_corroboration(asin: str) -> dict[str, object] | None:
    with _corroboration_cache_lock:
        cached = _corroboration_cache.get(asin)
        if not cached:
            return None
        expires_at, payload = cached
        if expires_at <= _utcnow():
            _corroboration_cache.pop(asin, None)
            return None
        # Return a copy so callers cannot mutate cache state by reference.
        return deepcopy(payload)


def _set_cached_corroboration(asin: str, payload: dict[str, object] | None) -> None:
    with _corroboration_cache_lock:
        now = _utcnow()
        while _corroboration_cache:
            oldest_key = next(iter(_corroboration_cache))
            expires_at, _ = _corroboration_cache[oldest_key]
            if expires_at > now:
                break
            _corroboration_cache.pop(oldest_key, None)
        if asin in _corroboration_cache:
            _corroboration_cache.pop(asin, None)
        while len(_corroboration_cache) >= MAX_CORROBORATION_CACHE_ITEMS:
            oldest_key = next(iter(_corroboration_cache))
            _corroboration_cache.pop(oldest_key, None)
        _corroboration_cache[asin] = (
            now + CORROBORATION_CACHE_TTL,
            deepcopy(payload or {}),
        )


def _merge_corroboration(
    current: dict[str, object] | None, instagram_payload: dict[str, object]
) -> dict[str, object]:
    merged = deepcopy(current or {})
    merged["instagram"] = deepcopy(instagram_payload or {})
    return merged


def _persist_instagram_corroboration(
    asin: str, instagram_payload: dict[str, object]
) -> None:
    # jsonb || is intentionally shallow here: we want to replace the top-level
    # instagram payload atomically rather than deep-merge nested summary/post keys.
    _safe_write(
        """
        WITH latest AS (
            SELECT id
            FROM discovery_alert
            WHERE source = 'kindle' AND source_ref->>'asin' = %s
            ORDER BY detected_date DESC
            LIMIT 1
        )
        UPDATE discovery_alert da
        SET corroboration = COALESCE(da.corroboration, '{}'::jsonb) || %s::jsonb
        FROM latest
        WHERE da.id = latest.id
        """,
        [asin, json.dumps({"instagram": instagram_payload})],
    )


def _get_cached_kindle_categories() -> list[dict[str, object]] | None:
    if KINDLE_CATEGORIES_CACHE_TTL_SECONDS <= 0:
        return None
    with _kindle_categories_cache_lock:
        global _kindle_categories_cache
        cached = _kindle_categories_cache
        if not cached:
            return None
        expires_at, payload = cached
        if expires_at <= _utcnow():
            _kindle_categories_cache = None
            return None
        # Return copies so consumers cannot mutate cached rows by reference.
        return [dict(row) for row in payload]


def _set_cached_kindle_categories(rows: list[dict[str, object]]) -> None:
    if KINDLE_CATEGORIES_CACHE_TTL_SECONDS <= 0:
        return
    with _kindle_categories_cache_lock:
        global _kindle_categories_cache
        snapshot = tuple(dict(row) for row in rows)
        _kindle_categories_cache = (
            _utcnow() + timedelta(seconds=KINDLE_CATEGORIES_CACHE_TTL_SECONDS),
            snapshot,
        )


def _invalidate_kindle_categories_cache() -> None:
    with _kindle_categories_cache_lock:
        global _kindle_categories_cache
        _kindle_categories_cache = None


def _keepa_json(
    path: str, params: dict[str, object], timeout: float | int
) -> dict[str, object]:
    try:
        response = requests.get(
            f"{KEEPA_API_BASE}/{path}", params=params, timeout=timeout
        )
        response.raise_for_status()
    except requests.Timeout as exc:
        raise HTTPException(status_code=504, detail="Keepa request timed out") from exc
    except requests.HTTPError as exc:
        status_code = (
            exc.response.status_code if exc.response is not None else "unknown"
        )
        raise HTTPException(
            status_code=502, detail=f"Keepa returned HTTP {status_code}"
        ) from exc
    except requests.RequestException as exc:
        raise HTTPException(
            status_code=502, detail="Failed to connect to Keepa"
        ) from exc

    try:
        data = response.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=502, detail="Keepa returned invalid JSON"
        ) from exc

    if not isinstance(data, dict):
        raise HTTPException(status_code=502, detail="Keepa returned an invalid payload")
    return data


def _default_keepa_category_context(
    amazon_node_id: str | int | None,
) -> dict[str, object]:
    return {
        "amazon_node_id": str(amazon_node_id or ""),
        "display_name": None,
        "category_path": None,
        "parent_path": None,
        "resolved": False,
        "is_noise": False,
    }


def _get_cached_keepa_category_context(
    amazon_node_id: str | int | None,
) -> dict[str, object] | None:
    key = str(amazon_node_id or "")
    if not key:
        return None
    with _keepa_category_context_cache_lock:
        cached = _keepa_category_context_cache.get(key)
        if not cached:
            return None
        expires_at, payload = cached
        if expires_at <= _utcnow():
            _keepa_category_context_cache.pop(key, None)
            return None
        return deepcopy(payload)


def _set_cached_keepa_category_context(
    amazon_node_id: str | int | None, payload: dict[str, object]
) -> None:
    key = str(amazon_node_id or "")
    if not key:
        return
    with _keepa_category_context_cache_lock:
        now = _utcnow()
        while _keepa_category_context_cache:
            oldest_key = next(iter(_keepa_category_context_cache))
            expires_at, _ = _keepa_category_context_cache[oldest_key]
            if expires_at > now:
                break
            _keepa_category_context_cache.pop(oldest_key, None)
        if key in _keepa_category_context_cache:
            _keepa_category_context_cache.pop(key, None)
        while len(_keepa_category_context_cache) >= MAX_KEEPA_CATEGORY_CONTEXT_ITEMS:
            oldest_key = next(iter(_keepa_category_context_cache))
            _keepa_category_context_cache.pop(oldest_key, None)
        _keepa_category_context_cache[key] = (
            now + KEEPA_CATEGORY_CONTEXT_CACHE_TTL,
            deepcopy(payload),
        )


def _lineage_part(node: dict[str, object]) -> str | None:
    context = str(node.get("context") or "").strip()
    name = str(node.get("name") or "").strip()
    if context and context != name:
        return context
    return name or context or None


def _looks_like_system_category(name: str | None) -> bool:
    value = (name or "").strip()
    if not value:
        return False
    return bool(_SYSTEM_CATEGORY_RE.match(value))


def _clean_keepa_lineage_parts(lineage: list[dict[str, object]]) -> list[str]:
    parts: list[str] = []
    for node in reversed(lineage):
        part = _lineage_part(node)
        if not part:
            continue
        if part.lower() in _ROOT_CATEGORY_NAMES:
            continue
        if parts and parts[-1].lower() == part.lower():
            continue
        parts.append(part)
    return parts


def _get_keepa_category_context(
    amazon_node_id: str | int | None, *, deadline: float | None = None
) -> dict[str, object]:
    cached = _get_cached_keepa_category_context(amazon_node_id)
    if cached is not None:
        return cached

    node_id = str(amazon_node_id or "")
    if not node_id:
        payload = _default_keepa_category_context(amazon_node_id)
        _set_cached_keepa_category_context(amazon_node_id, payload)
        return payload

    from config.settings import KEEPA_API_KEY

    if not KEEPA_API_KEY:
        payload = _default_keepa_category_context(node_id)
        _set_cached_keepa_category_context(node_id, payload)
        return payload

    if deadline is not None and _category_context_monotonic() >= deadline:
        logger.debug(
            "Skipping Keepa category lookup for node_id=%s because the request budget is exhausted",
            node_id,
        )
        return _default_keepa_category_context(node_id)

    lineage: list[dict[str, object]] = []
    budget_exhausted = False
    current = node_id
    try:
        for _ in range(KEEPA_CATEGORY_CONTEXT_MAX_LINEAGE_DEPTH):
            timeout = KEEPA_CATEGORY_CONTEXT_REQUEST_TIMEOUT_SECONDS
            if deadline is not None:
                remaining = deadline - _category_context_monotonic()
                if remaining <= 0:
                    budget_exhausted = True
                    break
                timeout = min(timeout, remaining)
            if timeout <= 0:
                budget_exhausted = True
                break
            data = _keepa_json(
                "category",
                {"key": KEEPA_API_KEY, "domain": 1, "category": current},
                timeout=timeout,
            )
            categories = data.get("categories", {})
            if not isinstance(categories, dict):
                break
            category = categories.get(current)
            if not isinstance(category, dict):
                break
            lineage.append(
                {
                    "node_id": current,
                    "name": category.get("name"),
                    "context": category.get("contextFreeName"),
                    "parent": category.get("parent"),
                }
            )
            parent = category.get("parent")
            if parent in (None, 0, "0"):
                break
            parent_id = str(parent)
            if parent_id == current:
                break
            current = parent_id
    except HTTPException:
        logger.debug(
            "Keepa category lookup failed for node_id=%s", node_id, exc_info=True
        )
    except Exception:
        logger.debug(
            "Unexpected Keepa category lookup failure for node_id=%s",
            node_id,
            exc_info=True,
        )

    if budget_exhausted:
        logger.debug(
            "Keepa category lookup budget exhausted for node_id=%s after %s lineage hops",
            node_id,
            len(lineage),
        )

    if not lineage:
        payload = _default_keepa_category_context(node_id)
        if not budget_exhausted:
            _set_cached_keepa_category_context(node_id, payload)
        return payload

    parts = _clean_keepa_lineage_parts(lineage)
    display_name = _lineage_part(lineage[0])
    path = " > ".join(parts) if parts else None
    parent_path = " > ".join(parts[:-1]) if len(parts) > 1 else None
    lower_parts = [part.lower() for part in parts]
    is_noise = any(part in _NOISY_CATEGORY_NAMES for part in lower_parts) or any(
        _looks_like_system_category(part) for part in parts
    )
    payload = {
        "amazon_node_id": node_id,
        "display_name": display_name,
        "category_path": path,
        "parent_path": parent_path,
        "resolved": bool(display_name),
        "is_noise": is_noise,
    }
    _set_cached_keepa_category_context(node_id, payload)
    return payload


def _category_sort_key(category: dict[str, object]) -> tuple[int, str, int]:
    timeline = category.get("timeline")
    latest_snapshot = ""
    if isinstance(timeline, list) and timeline:
        latest_point = timeline[-1]
        if isinstance(latest_point, dict):
            latest_snapshot = str(latest_point.get("snapshot_date") or "")
    category_id = category.get("category_id")
    try:
        sort_category_id = int(category_id or 0)
    except (TypeError, ValueError):
        sort_category_id = 0
    return (
        int(category.get("data_points") or 0),
        latest_snapshot,
        sort_category_id,
    )


def _merge_category_timelines(
    categories: list[dict[str, object]],
) -> list[dict[str, object]]:
    ordered_categories = sorted(categories, key=_category_sort_key, reverse=True)
    merged: dict[str, dict[str, object]] = {}
    for category in ordered_categories:
        timeline = category.get("timeline")
        if not isinstance(timeline, list):
            continue
        for point in timeline:
            if not isinstance(point, dict):
                continue
            snapshot_value = point.get("snapshot_date")
            snapshot_key = (
                snapshot_value.isoformat()
                if hasattr(snapshot_value, "isoformat")
                else str(snapshot_value or "")
            )
            if not snapshot_key:
                continue
            existing = merged.get(snapshot_key)
            price = point.get("price")
            bsr = point.get("bsr")
            if existing is None:
                merged[snapshot_key] = {
                    "snapshot_date": snapshot_key,
                    "bsr": bsr,
                    "price": price,
                }
                continue
            if existing.get("bsr") is None and bsr is not None:
                existing["bsr"] = bsr
            if existing.get("price") is None and price is not None:
                existing["price"] = price
    return [merged[key] for key in sorted(merged)]


def _enrich_raw_book_category(
    category: dict[str, object],
    duplicate_labels: dict[str, int],
    resolution_deadline: float | None = None,
) -> dict[str, object]:
    raw_name = str(category.get("category_name") or "")
    amazon_node_id = str(category.get("amazon_node_id") or "")
    duplicate_count = duplicate_labels.get(raw_name, 0)
    needs_context = raw_name.startswith("cat_") or duplicate_count > 1
    context = (
        _get_keepa_category_context(amazon_node_id, deadline=resolution_deadline)
        if needs_context
        else _default_keepa_category_context(amazon_node_id)
    )

    resolved_name = context.get("display_name")
    if not isinstance(resolved_name, str) or not resolved_name.strip():
        resolved_name = None
    visible_in_default = True
    note = None

    if raw_name.startswith("cat_"):
        if resolved_name and not context.get("is_noise"):
            note = f"Resolved from raw Amazon node {amazon_node_id}."
        else:
            visible_in_default = False
            note = (
                f"Amazon node {amazon_node_id} could not be resolved to a stable "
                "human label and is hidden by default."
            )
    elif context.get("is_noise"):
        visible_in_default = False
        note = (
            f"Amazon node {amazon_node_id} appears to be a custom-store or "
            "merchandising category and is hidden by default."
        )
    elif resolved_name and resolved_name != raw_name:
        note = (
            "Amazon labels this category inconsistently, so we show the more "
            "specific category name here."
        )
    elif duplicate_count > 1:
        note = (
            "Amazon uses this same short label for multiple category nodes. "
            "The cleaned view keeps the clearest breakdown."
        )

    return {
        "category_id": category.get("category_id"),
        "amazon_node_id": amazon_node_id,
        "category_name": raw_name,
        "resolved_name": resolved_name,
        "visible_in_default": visible_in_default,
        "data_points": int(category.get("data_points") or 0),
        "timeline": deepcopy(category.get("timeline") or []),
        "note": note,
        "category_path": category.get("category_path"),
        "parent_path": category.get("parent_path"),
        "resolved_path": context.get("category_path"),
    }


def _build_normalized_category(
    display_name: str, raw_categories: list[dict[str, object]]
) -> dict[str, object]:
    primary = max(raw_categories, key=_category_sort_key)
    merged_timeline = _merge_category_timelines(raw_categories)
    note = None
    if len(raw_categories) > 1:
        note = (
            f"Merged {len(raw_categories)} Amazon category nodes that surface as "
            f"{display_name}. Overlapping dates keep the primary node for "
            "consistency."
        )
    elif isinstance(primary.get("note"), str):
        note = primary["note"]
    source_category_ids: list[int] = []
    source_node_ids: list[str] = []
    for category in raw_categories:
        category_id = category.get("category_id")
        try:
            if category_id is not None:
                source_category_ids.append(int(category_id))
        except (TypeError, ValueError):
            pass
        amazon_node_id = category.get("amazon_node_id")
        node_id = str(amazon_node_id).strip() if amazon_node_id is not None else ""
        if node_id and node_id.lower() != "none":
            source_node_ids.append(node_id)
    return {
        "category_id": primary.get("category_id"),
        "category_name": display_name,
        "data_points": len(merged_timeline),
        "timeline": merged_timeline,
        "note": note,
        "source_category_ids": source_category_ids,
        "source_node_ids": source_node_ids,
    }


def _normalize_book_categories(
    raw_categories: list[dict[str, object]],
) -> dict[str, object]:
    if not raw_categories:
        return {"categories": [], "raw_categories": [], "category_note": None}

    duplicate_labels: dict[str, int] = {}
    for category in raw_categories:
        raw_name = str(category.get("category_name") or "")
        duplicate_labels[raw_name] = duplicate_labels.get(raw_name, 0) + 1

    resolution_deadline = None
    if KEEPA_CATEGORY_CONTEXT_TOTAL_TIMEOUT_SECONDS > 0:
        resolution_deadline = (
            _category_context_monotonic() + KEEPA_CATEGORY_CONTEXT_TOTAL_TIMEOUT_SECONDS
        )

    enriched_raw = [
        _enrich_raw_book_category(category, duplicate_labels, resolution_deadline)
        for category in raw_categories
    ]

    grouped: dict[str, list[dict[str, object]]] = {}
    for category in enriched_raw:
        if not category.get("visible_in_default"):
            continue
        display_name = str(category.get("resolved_name") or category["category_name"])
        grouped.setdefault(display_name, []).append(category)

    normalized = [
        _build_normalized_category(display_name, grouped[display_name])
        for display_name in sorted(grouped)
    ]

    if not normalized and enriched_raw:
        fallback = max(enriched_raw, key=_category_sort_key)
        fallback_name = str(
            fallback.get("resolved_name")
            or fallback.get("category_name")
            or "Amazon category"
        )
        normalized = [_build_normalized_category(fallback_name, [fallback])]
        if normalized[0].get("note") is None:
            normalized[0]["note"] = (
                "Only raw Amazon category nodes were available for this book."
            )

    hidden_count = sum(
        1 for category in enriched_raw if not category.get("visible_in_default")
    )
    renamed_count = sum(
        1
        for category in enriched_raw
        if category.get("resolved_name")
        and category["resolved_name"] != category["category_name"]
    )
    merged_count = sum(max(0, len(categories) - 1) for categories in grouped.values())
    category_note = None
    if hidden_count or renamed_count or merged_count:
        category_note = CATEGORY_CLEANUP_NOTE

    enriched_raw.sort(
        key=lambda category: (
            0 if category.get("visible_in_default") else 1,
            -(int(category.get("data_points") or 0)),
            str(category.get("resolved_name") or category.get("category_name") or ""),
        )
    )
    return {
        "categories": normalized,
        "raw_categories": enriched_raw,
        "category_note": category_note,
    }


def _book_categories_with_timeline(book_id: int) -> list[dict[str, object]]:
    rows = _safe_query(
        """
        SELECT
            kc.id AS category_id,
            kc.amazon_node_id,
            kc.category_name,
            kc.category_path,
            kc.parent_path,
            kr.snapshot_date,
            kr.bsr,
            kr.price
        FROM kindle_ranking kr
        JOIN kindle_category kc ON kc.id = kr.category_id
        WHERE kr.book_id = %s AND kr.bsr IS NOT NULL
        ORDER BY kc.category_name ASC, kr.snapshot_date ASC
        """,
        [book_id],
    )

    grouped: dict[int, dict[str, object]] = {}
    for row in rows:
        cat_id = row["category_id"]
        category = grouped.get(cat_id)
        if category is None:
            category = {
                "category_id": cat_id,
                "amazon_node_id": row.get("amazon_node_id"),
                "category_name": row["category_name"],
                "category_path": row.get("category_path"),
                "parent_path": row.get("parent_path"),
                "data_points": 0,
                "timeline": [],
            }
            grouped[cat_id] = category

        category["data_points"] = int(category["data_points"]) + 1
        timeline = category["timeline"]
        if not isinstance(timeline, list):
            timeline = []
            category["timeline"] = timeline
        timeline.append(
            {
                "snapshot_date": (
                    row["snapshot_date"].isoformat()
                    if hasattr(row["snapshot_date"], "isoformat")
                    else row["snapshot_date"]
                ),
                "bsr": row["bsr"],
                "price": row["price"],
            }
        )

    return list(grouped.values())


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
    term = f"%{q}%"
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
        WHERE kb.title ILIKE %s
           OR kb.author ILIKE %s
           OR kb.asin ILIKE %s
        ORDER BY la.detected_date DESC NULLS LAST, kb.title ASC
        LIMIT %s
        """,
        [term, term, term, limit],
    )

    results = []
    seen_titles: set[str] = set()
    for r in kindle_rows:
        topic_id = r.get("alert_topic_id")
        results.append(
            {
                "book_id": r["book_id"],
                "asin": r["asin"],
                "title": r["title"],
                "author": r["author"],
                "kindle_unlimited": r["kindle_unlimited"],
                "alert_id": r["alert_id"],
                "alert_status": r["alert_status"],
                "detected_date": r.get("detected_date"),
                "bsr_current": r.get("bsr_current"),
                "bsr_improvement": r.get("bsr_improvement"),
                "topic_id": topic_id,
                "watchlist_active": r.get("watchlist_active"),
                "source": "kindle",
                "total_views": None,
                "post_count": None,
            }
        )
        seen_titles.add(r["title"].lower())

    remaining = limit - len(results)
    if remaining > 0:
        tiktok_rows = _safe_query(
            """
            SELECT book_title, book_author, post_count, total_views, topic_id
            FROM tiktok_book_mention
            WHERE book_title ILIKE %s
               OR book_author ILIKE %s
            ORDER BY total_views DESC
            LIMIT %s
            """,
            [term, term, remaining],
        )
        tt_topic_ids = [
            r["topic_id"] for r in tiktok_rows if r.get("topic_id") is not None
        ]
        watchlist_lookup: dict[int, bool] = {}
        if tt_topic_ids:
            tw_rows = _safe_query(
                "SELECT topic_id, is_active FROM topic_watchlist WHERE topic_id = ANY(%s)",
                [tt_topic_ids],
            )
            watchlist_lookup = {r["topic_id"]: r["is_active"] for r in tw_rows}

        for r in tiktok_rows:
            if r["book_title"].lower() in seen_titles:
                continue
            tt_topic = r.get("topic_id")
            tw_active = watchlist_lookup.get(tt_topic) if tt_topic else None
            results.append(
                {
                    "book_id": None,
                    "asin": None,
                    "title": r["book_title"],
                    "author": r.get("book_author"),
                    "kindle_unlimited": None,
                    "alert_id": None,
                    "alert_status": None,
                    "detected_date": None,
                    "bsr_current": None,
                    "bsr_improvement": None,
                    "topic_id": tt_topic,
                    "watchlist_active": tw_active,
                    "source": "tiktok",
                    "total_views": r.get("total_views"),
                    "post_count": r.get("post_count"),
                }
            )

    return {"items": results}


@router.get("/api/kindle/bsr-timeline")
def kindle_bsr_timeline(book_id: int, category_id: int):
    rows = _safe_query(
        """
        SELECT snapshot_date, bsr, price, rank_position
        FROM kindle_ranking
        WHERE book_id = %s AND category_id = %s AND bsr IS NOT NULL
        ORDER BY snapshot_date ASC
        """,
        (book_id, category_id),
    )
    return {"items": rows}


@router.get("/api/kindle/categories")
def kindle_categories():
    cached = _get_cached_kindle_categories()
    if cached is not None:
        return {"items": cached}

    rows = _safe_query(
        """
        WITH rank_counts AS (
            SELECT category_id, COUNT(*) AS row_count
            FROM kindle_ranking
            GROUP BY category_id
        ),
        ranked AS (
            SELECT
                kc.id,
                kc.amazon_node_id,
                kc.category_name,
                kc.parent_path,
                kc.category_path,
                kc.tracked,
                ROW_NUMBER() OVER (
                    PARTITION BY kc.category_name
                    ORDER BY COALESCE(rc.row_count, 0) DESC, kc.id DESC
                ) AS rn
            FROM kindle_category kc
            LEFT JOIN rank_counts rc ON rc.category_id = kc.id
            WHERE kc.category_name NOT LIKE %s ESCAPE '\\'
        )
        SELECT id, amazon_node_id, category_name, parent_path, category_path, tracked
        FROM ranked
        WHERE rn = 1
        ORDER BY category_name ASC
        """,
        [r"cat\_%"],
    )
    _set_cached_kindle_categories(rows)
    return {"items": rows}


@router.get("/api/kindle/categories/tracked")
def kindle_categories_tracked():
    rows = _safe_query(
        """
        SELECT id, category_name, amazon_node_id
        FROM kindle_category
        WHERE tracked = TRUE
        ORDER BY category_name
        """
    )
    return {"items": rows}


class SetTrackedRequest(BaseModel):
    track_ids: list[int] = Field(default_factory=list)
    untrack_ids: list[int] = Field(default_factory=list)


@router.post("/api/kindle/categories/set-tracked")
def kindle_set_tracked(payload: SetTrackedRequest):
    if payload.track_ids:
        _safe_write(
            "UPDATE kindle_category SET tracked = TRUE WHERE id = ANY(%s)",
            [payload.track_ids],
        )
    if payload.untrack_ids:
        _safe_write(
            "UPDATE kindle_category SET tracked = FALSE WHERE id = ANY(%s)",
            [payload.untrack_ids],
        )
    _invalidate_kindle_categories_cache()
    return {"ok": True}


@router.get("/api/kindle/categories/history")
def kindle_category_history():
    rows = _safe_query(
        """
        SELECT kc.id, kc.category_name, kc.amazon_node_id,
               COUNT(DISTINCT kr.snapshot_date) as days_with_data
        FROM kindle_category kc
        LEFT JOIN kindle_ranking kr ON kr.category_id = kc.id
        WHERE kc.tracked = TRUE
        GROUP BY kc.id, kc.category_name, kc.amazon_node_id
        ORDER BY kc.category_name
        """
    )
    return {"items": rows}


@router.get("/api/kindle/categories/stats")
def kindle_category_stats():
    rows = _safe_query(
        """
        SELECT kc.id, kc.category_name, kc.amazon_node_id, kc.tracked,
               COUNT(DISTINCT kr.book_id) as books_tracked,
               COUNT(DISTINCT CASE WHEN kr.snapshot_date >= CURRENT_DATE - INTERVAL '7 days'
                     THEN kr.book_id END) as books_recent,
               COUNT(DISTINCT kr.snapshot_date) as days_with_data,
               MIN(kr.snapshot_date) as first_scan,
               MAX(kr.snapshot_date) as last_scan
        FROM kindle_category kc
        LEFT JOIN kindle_ranking kr ON kr.category_id = kc.id
        GROUP BY kc.id, kc.category_name, kc.amazon_node_id
        ORDER BY kc.tracked DESC, kc.category_name
        """
    )
    return {"items": rows}


# --- Discoveries (GT/YT) ---


class DiscoveryTrackRequest(BaseModel):
    title: str


@router.post("/api/discoveries/google-trends/track")
def track_google_trends(payload: DiscoveryTrackRequest):
    from engine.topic_resolver import create_topic as create_topic_impl

    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Title required")
    topic_id = create_topic_impl(payload.title.strip())
    try:
        _safe_write(
            """
            INSERT INTO topic_watchlist (topic_id, is_active, added_at)
            VALUES (%s, TRUE, NOW())
            ON CONFLICT (topic_id) DO UPDATE
            SET is_active = TRUE
            """,
            [topic_id],
        )
    except Exception:
        logger.warning(
            "Failed to auto-add topic %s to watchlist (google-trends track)",
            topic_id,
            exc_info=True,
        )
    _safe_write(
        "UPDATE google_trends_discovery SET topic_id = %s WHERE topic_title = %s AND topic_id IS NULL",
        [topic_id, payload.title],
    )
    return {"topic_id": topic_id}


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
    for p in products:
        if not isinstance(p, dict):
            continue

        title = p.get("title")
        author = p.get("author")
        score, matched_count, strong_match = _keepa_relevance(
            query_tokens,
            query_phrase,
            str(title) if title is not None else None,
            str(author) if author is not None else None,
        )

        images_csv = p.get("imagesCSV", "")
        image_url = None
        if images_csv:
            first_img = images_csv.split(",")[0]
            image_url = f"https://images-na.ssl-images-amazon.com/images/I/{first_img}"
        ranked_items.append(
            {
                "asin": p.get("asin"),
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


def _build_book_summary(asin: str) -> dict[str, object] | None:
    existing_rows = _safe_query(
        """
        SELECT
            id,
            asin,
            title,
            author,
            price,
            kindle_unlimited,
            star_rating,
            review_count,
            note,
            note_updated_at
        FROM kindle_book
        WHERE asin = %s
        """,
        [asin],
    )
    if not existing_rows:
        return None
    book = existing_rows[0]
    book_id = book["id"]

    latest_rows = _safe_query(
        """
        SELECT MAX(snapshot_date) AS latest_snapshot
        FROM kindle_ranking
        WHERE book_id = %s AND bsr IS NOT NULL
        """,
        [book_id],
    )
    latest_snapshot = latest_rows[0]["latest_snapshot"] if latest_rows else None

    raw_categories = _book_categories_with_timeline(book_id)
    normalized_categories = _normalize_book_categories(raw_categories)

    alert_rows = _safe_query(
        """
        SELECT id, status, topic_id, corroboration
        FROM discovery_alert
        WHERE source = 'kindle' AND source_ref->>'asin' = %s
        ORDER BY detected_date DESC
        LIMIT 1
        """,
        [asin],
    )
    alert = None
    alert_corroboration = None
    if alert_rows:
        alert = {
            "id": alert_rows[0]["id"],
            "status": alert_rows[0]["status"],
            "topic_id": alert_rows[0]["topic_id"],
        }
        if isinstance(alert_rows[0].get("corroboration"), dict):
            alert_corroboration = alert_rows[0]["corroboration"]

    cached_corroboration = _get_cached_corroboration(asin)
    if cached_corroboration is not None:
        corroboration = cached_corroboration
    elif alert_corroboration is not None:
        corroboration = alert_corroboration
        _set_cached_corroboration(asin, corroboration)
    else:
        corroboration = None

    return {
        "book": book,
        "categories": normalized_categories["categories"],
        "raw_categories": normalized_categories["raw_categories"],
        "category_note": normalized_categories["category_note"],
        "corroboration": corroboration,
        "alert": alert,
        "latest_snapshot": latest_snapshot.isoformat() if latest_snapshot else None,
    }


@router.get("/api/kindle/book/{asin}/summary")
def kindle_book_summary(asin: str):
    result = _build_book_summary(asin)
    if result is None:
        raise HTTPException(status_code=404, detail="Book not found")
    return result


class BookNoteUpdateRequest(BaseModel):
    note: str = Field(default="", max_length=10000)


@router.post("/api/kindle/book/{asin}/note")
def kindle_book_update_note(asin: str, payload: BookNoteUpdateRequest):
    normalized_note = payload.note if payload.note.strip() else None
    rows = _safe_write(
        """
        UPDATE kindle_book
        SET note = %s,
            note_updated_at = NOW()
        WHERE asin = %s
        RETURNING note, note_updated_at
        """,
        [normalized_note, asin],
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Book not found")
    row = rows[0]
    return {
        "note": row.get("note"),
        "note_updated_at": row.get("note_updated_at"),
    }


@router.post("/api/kindle/book/{asin}/instagram/refresh")
def kindle_book_refresh_instagram(asin: str, force: bool = Query(False)):
    summary = _build_book_summary(asin)
    if summary is None:
        raise HTTPException(status_code=404, detail="Book not found")

    from engine.bsr_detector import corroborate_instagram_for_book

    book = summary.get("book") if isinstance(summary.get("book"), dict) else {}
    current_corroboration = (
        summary.get("corroboration")
        if isinstance(summary.get("corroboration"), dict)
        else None
    )
    existing_instagram = (
        current_corroboration.get("instagram")
        if isinstance(current_corroboration, dict)
        and isinstance(current_corroboration.get("instagram"), dict)
        else None
    )
    instagram = corroborate_instagram_for_book(
        asin,
        str(book.get("title", "")),
        str(book.get("author", "")),
        force=force,
        existing_instagram=existing_instagram,
    )
    if not isinstance(instagram, dict):
        instagram = {}

    merged = _merge_corroboration(
        current_corroboration,
        instagram,
    )
    _set_cached_corroboration(asin, merged)
    _persist_instagram_corroboration(asin, instagram)
    summary["corroboration"] = merged

    return {
        "instagram": instagram,
        "corroboration": merged,
    }


@router.get("/api/kindle/book/{asin}/full")
def kindle_book_full(asin: str, refresh: bool = Query(False)):
    from config.settings import KEEPA_API_KEY

    if not KEEPA_API_KEY:
        raise HTTPException(status_code=503, detail="KEEPA_API_KEY not configured")

    if not refresh:
        summary = _build_book_summary(asin)
        if summary is not None:
            if summary.get("corroboration") is None:
                from engine.bsr_detector import corroborate_spike

                book = summary["book"]
                if isinstance(book, dict):
                    corr = corroborate_spike(
                        asin, str(book.get("title", "")), str(book.get("author", ""))
                    )
                    if not isinstance(corr, dict):
                        corr = {}
                    _set_cached_corroboration(asin, corr)
                    summary["corroboration"] = corr
            return summary

    from scripts.scan_kindle_categories import (
        _get_or_create_category,
        extract_current_price,
        store_bsr_history,
        upsert_book,
    )

    keepa_data = _keepa_json(
        "product",
        {
            "key": KEEPA_API_KEY,
            "domain": 1,
            "asin": asin,
            "history": 1,
            "rating": 1,
        },
        timeout=60,
    )
    products = keepa_data.get("products", [])
    if not isinstance(products, list) or not products:
        raise HTTPException(status_code=404, detail="Product not found on Keepa")
    product = products[0]
    if not isinstance(product, dict):
        raise HTTPException(
            status_code=502, detail="Keepa returned invalid product data"
        )

    price = extract_current_price(product)
    book_id = upsert_book(product, price)
    if book_id is None:
        raise HTTPException(status_code=500, detail="Failed to upsert book")

    primary_cat_id = _get_or_create_category("133140", "Kindle Store")
    store_bsr_history(product, book_id, primary_cat_id)
    # Refresh path can create categories via Keepa ingest helpers.
    _invalidate_kindle_categories_cache()

    raw_categories = _book_categories_with_timeline(book_id)
    normalized_categories = _normalize_book_categories(raw_categories)

    book_rows = _safe_query(
        """
        SELECT
            id,
            asin,
            title,
            author,
            price,
            kindle_unlimited,
            star_rating,
            review_count,
            note,
            note_updated_at
        FROM kindle_book
        WHERE id = %s
        """,
        [book_id],
    )
    book = book_rows[0] if book_rows else {}

    alert_rows = _safe_query(
        """
        SELECT id, status, topic_id, corroboration
        FROM discovery_alert
        WHERE source = 'kindle' AND source_ref->>'asin' = %s
        ORDER BY detected_date DESC
        LIMIT 1
        """,
        [asin],
    )
    alert = None
    if alert_rows:
        alert = {
            "id": alert_rows[0]["id"],
            "status": alert_rows[0]["status"],
            "topic_id": alert_rows[0]["topic_id"],
        }

    from engine.bsr_detector import corroborate_spike

    title = str(product.get("title", ""))
    author = str(product.get("author", ""))
    corroboration = corroborate_spike(asin, title, author)
    if not isinstance(corroboration, dict):
        corroboration = {}
    _set_cached_corroboration(asin, corroboration)

    return {
        "book": book,
        "categories": normalized_categories["categories"],
        "raw_categories": normalized_categories["raw_categories"],
        "category_note": normalized_categories["category_note"],
        "corroboration": corroboration,
        "alert": alert,
    }


@router.get("/api/kindle/book/{book_id}/all-categories")
def kindle_book_all_categories(book_id: int):
    return {"items": _book_categories_with_timeline(book_id)}


@router.post("/api/discoveries/youtube/track")
def track_youtube(payload: DiscoveryTrackRequest):
    from engine.topic_resolver import create_topic as create_topic_impl

    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Title required")
    topic_id = create_topic_impl(payload.title.strip()[:120])
    try:
        _safe_write(
            """
            INSERT INTO topic_watchlist (topic_id, is_active, added_at)
            VALUES (%s, TRUE, NOW())
            ON CONFLICT (topic_id) DO UPDATE
            SET is_active = TRUE
            """,
            [topic_id],
        )
    except Exception:
        logger.warning(
            "Failed to auto-add topic %s to watchlist (youtube track)",
            topic_id,
            exc_info=True,
        )
    return {"topic_id": topic_id}
