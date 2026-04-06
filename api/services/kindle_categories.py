from __future__ import annotations

import logging
import os
import re
import time
from copy import deepcopy
from datetime import timedelta

import requests
from fastapi import HTTPException

from api.helpers import _safe_query
from api.utils.cache import TTLCache

logger = logging.getLogger(__name__)

KEEPA_API_BASE = "https://api.keepa.com"
KINDLE_CATEGORIES_CACHE_TTL_SECONDS = int(
    os.getenv("KINDLE_CATEGORIES_CACHE_TTL_SECONDS", "60")
)
_kindle_categories_cache = TTLCache(
    ttl=timedelta(seconds=max(KINDLE_CATEGORIES_CACHE_TTL_SECONDS, 1))
)
KEEPA_CATEGORY_CONTEXT_CACHE_TTL = timedelta(hours=24)
MAX_KEEPA_CATEGORY_CONTEXT_ITEMS = 2000
KEEPA_CATEGORY_CONTEXT_MAX_LINEAGE_DEPTH = 6
KEEPA_CATEGORY_CONTEXT_REQUEST_TIMEOUT_SECONDS = float(
    os.getenv("KEEPA_CATEGORY_CONTEXT_REQUEST_TIMEOUT_SECONDS", "5")
)
KEEPA_CATEGORY_CONTEXT_TOTAL_TIMEOUT_SECONDS = float(
    os.getenv("KEEPA_CATEGORY_CONTEXT_TOTAL_TIMEOUT_SECONDS", "8")
)
_keepa_category_context_cache = TTLCache(
    ttl=KEEPA_CATEGORY_CONTEXT_CACHE_TTL, max_items=MAX_KEEPA_CATEGORY_CONTEXT_ITEMS
)
_NOISY_CATEGORY_NAMES = {"custom stores", "self service", "whispersync for voice"}
_SYSTEM_CATEGORY_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f-]{20,}_[0-9]+$", re.IGNORECASE)
_ROOT_CATEGORY_NAMES = {"kindle store", "categories", "books", "subjects"}
CATEGORY_CLEANUP_NOTE = (
    "Amazon/Keepa sometimes returns overlapping or raw category nodes. "
    "We clean those up here so you see the clearest category view."
)
_category_context_monotonic = time.monotonic

_CATEGORIES_CACHE_KEY = "__all__"


def _get_cached_kindle_categories() -> list[dict[str, object]] | None:
    if KINDLE_CATEGORIES_CACHE_TTL_SECONDS <= 0:
        return None
    return _kindle_categories_cache.get(_CATEGORIES_CACHE_KEY)


def _set_cached_kindle_categories(rows: list[dict[str, object]]) -> None:
    if KINDLE_CATEGORIES_CACHE_TTL_SECONDS <= 0:
        return
    _kindle_categories_cache.set(_CATEGORIES_CACHE_KEY, [dict(row) for row in rows])


def _invalidate_kindle_categories_cache() -> None:
    _kindle_categories_cache.invalidate()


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
    return _keepa_category_context_cache.get(key)


def _set_cached_keepa_category_context(
    amazon_node_id: str | int | None, payload: dict[str, object]
) -> None:
    key = str(amazon_node_id or "")
    if not key:
        return
    _keepa_category_context_cache.set(key, payload)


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


def _tracking_category_from_normalized(
    normalized_payload: dict[str, object] | None,
) -> str | None:
    if not isinstance(normalized_payload, dict):
        return None

    raw_categories = normalized_payload.get("raw_categories")
    visible_raw_exists = False
    if isinstance(raw_categories, list) and raw_categories:
        visible_raw_exists = any(
            isinstance(category, dict) and bool(category.get("visible_in_default"))
            for category in raw_categories
        )
        if not visible_raw_exists:
            return None

    categories = normalized_payload.get("categories")
    if not isinstance(categories, list):
        return None

    candidates = [
        category
        for category in categories
        if isinstance(category, dict)
        and str(category.get("category_name") or "").strip()
    ]
    if not candidates:
        return None

    selected = max(candidates, key=_category_sort_key)
    name = str(selected.get("category_name") or "").strip()
    return name or None


def _tracking_categories_for_book_ids(book_ids: list[int]) -> dict[int, str | None]:
    if not book_ids:
        return {}

    deduped_book_ids = list(
        dict.fromkeys(int(book_id) for book_id in book_ids if book_id)
    )
    if not deduped_book_ids:
        return {}

    rows = _safe_query(
        """
        SELECT
            kr.book_id,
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
        WHERE kr.book_id = ANY(%s) AND kr.bsr IS NOT NULL
        ORDER BY kr.book_id ASC, kc.category_name ASC, kr.snapshot_date ASC
        """,
        [deduped_book_ids],
    )

    grouped_books: dict[int, dict[int, dict[str, object]]] = {
        book_id: {} for book_id in deduped_book_ids
    }
    for row in rows:
        book_id = int(row["book_id"])
        book_categories = grouped_books.setdefault(book_id, {})
        cat_id = row["category_id"]
        category = book_categories.get(cat_id)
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
            book_categories[cat_id] = category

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

    return {
        book_id: _tracking_category_from_normalized(
            _normalize_book_categories(list(categories.values()))
        )
        for book_id, categories in grouped_books.items()
    }


def _tracked_category_names_for_book_ids(book_ids: list[int]) -> dict[int, str | None]:
    """Return the best stored tracked category label for each book.

    This is the cheap fallback used by alert/dashboard list rendering. It
    intentionally stays inside Postgres and does not attempt the richer Keepa
    normalization path used by search/detail flows.
    """
    if not book_ids:
        return {}

    deduped_book_ids = list(
        dict.fromkeys(int(book_id) for book_id in book_ids if book_id)
    )
    if not deduped_book_ids:
        return {}

    rows = _safe_query(
        """
        WITH ranked AS (
            SELECT
                kr.book_id,
                kc.category_name,
                COUNT(*) AS row_count,
                MAX(kr.snapshot_date) AS last_snapshot_date,
                MIN(kr.bsr) AS best_bsr,
                ROW_NUMBER() OVER (
                    PARTITION BY kr.book_id
                    ORDER BY
                        COUNT(*) DESC,
                        MAX(kr.snapshot_date) DESC,
                        MIN(kr.bsr) ASC,
                        kc.category_name ASC
                ) AS rn
            FROM kindle_ranking kr
            JOIN kindle_category kc ON kc.id = kr.category_id
            WHERE kr.book_id = ANY(%s)
              AND kr.bsr IS NOT NULL
              AND kc.tracked = TRUE
            GROUP BY kr.book_id, kc.category_name
        )
        SELECT book_id, category_name
        FROM ranked
        WHERE rn = 1
        """,
        [deduped_book_ids],
    )
    resolved = {
        int(row["book_id"]): str(row["category_name"]).strip() or None for row in rows
    }
    return {book_id: resolved.get(book_id) for book_id in deduped_book_ids}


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


__all__ = [
    "CATEGORY_CLEANUP_NOTE",
    "KEEPA_CATEGORY_CONTEXT_TOTAL_TIMEOUT_SECONDS",
    "_book_categories_with_timeline",
    "_build_normalized_category",
    "_category_context_monotonic",
    "_default_keepa_category_context",
    "_get_cached_keepa_category_context",
    "_get_cached_kindle_categories",
    "_get_keepa_category_context",
    "_invalidate_kindle_categories_cache",
    "_keepa_json",
    "_normalize_book_categories",
    "_tracked_category_names_for_book_ids",
    "_tracking_categories_for_book_ids",
    "_tracking_category_from_normalized",
    "_set_cached_keepa_category_context",
    "_set_cached_kindle_categories",
]
