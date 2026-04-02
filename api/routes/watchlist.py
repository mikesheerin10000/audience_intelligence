from __future__ import annotations

import logging

from fastapi import APIRouter, Query

from api.helpers import WatchlistUpdate, _safe_query, _safe_transaction, _safe_write
from scripts.prune_topic_sources import live_source_config, normalized_snapshot_sources

logger = logging.getLogger(__name__)

router = APIRouter()


def watchlist_supported() -> bool:
    try:
        _ = _safe_query("SELECT 1 FROM topic_watchlist LIMIT 1")
        return True
    except Exception:
        logger.debug("topic_watchlist table not available", exc_info=True)
        return False


def bootstrap_watchlist_from_kindle_topics():
    if not watchlist_supported():
        return
    try:
        existing = _safe_query(
            "SELECT COUNT(*) as n FROM topic_watchlist WHERE is_active = TRUE"
        )
        if existing and int(existing[0].get("n") or 0) > 0:
            return
    except Exception:
        logger.warning(
            "Failed to check watchlist count during bootstrap", exc_info=True
        )
        return

    try:
        kindle_topics = _safe_query(
            """
            SELECT id
            FROM topic
            WHERE status = 'active'
              AND (
                (source_config->'keepa'->'asins') IS NOT NULL
                OR EXISTS (
                    SELECT 1 FROM signal_snapshot ss
                    WHERE ss.topic_id = topic.id AND ss.source = 'kindle'
                    LIMIT 1
                )
              )
            ORDER BY updated_at DESC
            """
        )
        for r in kindle_topics:
            _safe_write(
                """
                INSERT INTO topic_watchlist (topic_id, is_active, added_at)
                VALUES (%s, TRUE, NOW())
                ON CONFLICT (topic_id) DO UPDATE
                SET is_active = TRUE
                """,
                [r["id"]],
            )
    except Exception:
        logger.warning(
            "Failed to bootstrap watchlist from Kindle topics", exc_info=True
        )
        return


@router.get("/api/watchlist/status")
def watchlist_status():
    return {"supported": watchlist_supported()}


@router.post("/api/watchlist/bootstrap")
def watchlist_bootstrap():
    bootstrap_watchlist_from_kindle_topics()
    return {"ok": True}


@router.get("/api/watchlist/topics")
def watchlist_topics(kindle_only: bool = Query(True)):
    if not watchlist_supported():
        return {"items": []}
    where_kindle = ""
    if kindle_only:
        where_kindle = """
          AND (
            (t.source_config->'keepa'->'asins') IS NOT NULL
            OR EXISTS (
                SELECT 1 FROM signal_snapshot ss
                WHERE ss.topic_id = t.id AND ss.source = 'kindle'
                LIMIT 1
            )
          )
        """
    rows = _safe_query(
        f"""
        SELECT tw.topic_id as id,
               t.display_name,
               COALESCE(kc.category_name, t.category) as category,
               t.subcategory,
               t.status,
               t.source_config,
               EXISTS (SELECT 1 FROM signal_snapshot ss WHERE ss.topic_id = t.id LIMIT 1) as has_signals,
               tw.sort_order,
               tw.last_seen_snapshot_date,
               tw.last_seen_at
        FROM topic_watchlist tw
        JOIN topic t ON t.id = tw.topic_id
        LEFT JOIN (
            SELECT DISTINCT ON (topic_id)
                   topic_id, details->>'category_name' AS category_name
            FROM discovery_alert
            WHERE source = 'kindle'
            ORDER BY topic_id, detected_date DESC
        ) kc ON kc.topic_id = t.id
        WHERE tw.is_active = TRUE
          AND t.status IN ('active', 'watching')
          {where_kindle}
        ORDER BY tw.sort_order ASC, t.display_name ASC
        """
    )
    return {"items": rows}


@router.get("/api/watchlist/archived")
def watchlist_archived():
    if not watchlist_supported():
        return {"items": []}
    rows = _safe_query(
        """
        SELECT tw.topic_id as id,
               t.display_name,
               COALESCE(kc.category_name, t.category) as category,
               t.subcategory,
               t.status,
               t.source_config,
               EXISTS (SELECT 1 FROM signal_snapshot ss WHERE ss.topic_id = t.id LIMIT 1) as has_signals,
               COALESCE(
                   (
                       SELECT JSONB_OBJECT_AGG(snapshot_counts.source, snapshot_counts.source_count)
                       FROM (
                           SELECT source, COUNT(*) AS source_count
                           FROM signal_snapshot
                           WHERE topic_id = t.id
                           GROUP BY source
                       ) snapshot_counts
                   ),
                   '{}'::jsonb
               ) AS snapshot_sources
        FROM topic_watchlist tw
        JOIN topic t ON t.id = tw.topic_id
        LEFT JOIN (
            SELECT DISTINCT ON (topic_id)
                   topic_id, details->>'category_name' AS category_name
            FROM discovery_alert
            WHERE source = 'kindle'
            ORDER BY topic_id, detected_date DESC
        ) kc ON kc.topic_id = t.id
        WHERE tw.is_active = FALSE
          AND t.status IN ('active', 'watching')
        ORDER BY t.display_name ASC
        """
    )
    items = []
    for row in rows:
        snapshot_sources = normalized_snapshot_sources(row.get("snapshot_sources"))
        source_config = live_source_config(row.get("source_config"), snapshot_sources)
        if not row.get("has_signals") and not source_config:
            continue
        row["source_config"] = source_config
        items.append(row)
    return {"items": items}


@router.post("/api/watchlist/add")
def watchlist_add(payload: WatchlistUpdate):
    if not watchlist_supported():
        return {"ok": False}
    if not payload.topic_ids:
        return {"ok": True}
    writes: list[tuple[str, list | None]] = []
    for topic_id in payload.topic_ids:
        writes.append(
            (
                """
                INSERT INTO topic_watchlist (topic_id, is_active, added_at)
                VALUES (%s, TRUE, NOW())
                ON CONFLICT (topic_id) DO UPDATE
                SET is_active = TRUE
                """,
                [topic_id],
            )
        )
    writes.append(
        (
            """
            UPDATE discovery_alert
            SET status = 'archived', updated_at = NOW()
            WHERE topic_id = ANY(%s) AND status = 'dismissed'
            """,
            [payload.topic_ids],
        )
    )
    _safe_transaction(writes)
    return {"ok": True}


@router.post("/api/watchlist/remove")
def watchlist_remove(payload: WatchlistUpdate):
    if not watchlist_supported():
        return {"ok": False}
    if payload.topic_ids:
        _safe_transaction(
            [
                (
                    "UPDATE topic_watchlist SET is_active = FALSE WHERE topic_id = ANY(%s)",
                    [payload.topic_ids],
                ),
                (
                    """
                UPDATE discovery_alert
                SET status = 'dismissed', updated_at = NOW()
                WHERE topic_id = ANY(%s) AND status IN ('new', 'promoted')
                """,
                    [payload.topic_ids],
                ),
            ]
        )
    return {"ok": True}


@router.post("/api/watchlist/clear")
def watchlist_clear(payload: WatchlistUpdate):
    if not watchlist_supported():
        return {"ok": False}
    if payload.topic_ids:
        _safe_transaction(
            [
                (
                    "UPDATE topic_watchlist SET is_active = FALSE WHERE topic_id = ANY(%s)",
                    [payload.topic_ids],
                ),
                (
                    """
                UPDATE discovery_alert
                SET status = 'dismissed', updated_at = NOW()
                WHERE topic_id = ANY(%s) AND status IN ('new', 'promoted')
                """,
                    [payload.topic_ids],
                ),
            ]
        )
    else:
        _safe_transaction(
            [
                (
                    "UPDATE topic_watchlist SET is_active = FALSE WHERE is_active = TRUE",
                    None,
                ),
                (
                    """
                UPDATE discovery_alert
                SET status = 'dismissed', updated_at = NOW()
                WHERE status IN ('new', 'promoted')
                  AND topic_id IN (SELECT topic_id FROM topic_watchlist)
                """,
                    None,
                ),
            ]
        )
    return {"ok": True}


@router.post("/api/watchlist/mark-seen")
def watchlist_mark_seen(payload: WatchlistUpdate):
    if not watchlist_supported() or not payload.topic_ids:
        return {"ok": False}
    _safe_write(
        """
        UPDATE topic_watchlist tw
        SET last_seen_snapshot_date = s.max_date,
            last_seen_at = NOW()
        FROM (
            SELECT topic_id, MAX(snapshot_date) as max_date
            FROM signal_snapshot
            WHERE topic_id = ANY(%s)
            GROUP BY topic_id
        ) s
        WHERE tw.topic_id = s.topic_id
          AND tw.topic_id = ANY(%s)
          AND tw.is_active = TRUE
        """,
        [payload.topic_ids, payload.topic_ids],
    )
    _safe_write(
        """
        UPDATE topic_watchlist
        SET last_seen_at = NOW()
        WHERE topic_id = ANY(%s)
          AND is_active = TRUE
          AND last_seen_at IS NULL
        """,
        [payload.topic_ids],
    )
    return {"ok": True}
