import json
import logging
import os
import subprocess
import sys

from db.connection import execute_query, execute_write, get_cursor

logger = logging.getLogger(__name__)

AUTO_PROMOTE_HIGH = os.getenv("AUTO_PROMOTE_HIGH", "1") != "0"
PYTHON = sys.executable


def load_topic_config(topic_id: int) -> dict:
    existing = execute_query(
        "SELECT source_config FROM topic WHERE id = %s", [topic_id]
    )
    if existing and existing[0].get("source_config"):
        raw = existing[0]["source_config"]
        return raw if isinstance(raw, dict) else json.loads(raw)
    return {}


def build_promote_writes(
    topic_id: int,
    alert_id: int,
    source: str,
    ref: dict,
    alert: dict,
    category: str | None = None,
) -> list[tuple[str, list | None]]:
    writes: list[tuple[str, list | None]] = []

    if category:
        writes.append(
            (
                "UPDATE topic SET category = %s, updated_at = NOW() WHERE id = %s",
                [category, topic_id],
            )
        )

    if source == "kindle":
        asin = ref.get("asin")
        if asin:
            config = load_topic_config(topic_id)
            keepa_cfg = config.get("keepa", {})
            existing_asins = keepa_cfg.get("asins", {})
            if isinstance(existing_asins, list):
                existing_asins = {a: "" for a in existing_asins}
            elif not isinstance(existing_asins, dict):
                existing_asins = {}
            existing_asins[asin] = alert["subject_title"]
            keepa_cfg["asins"] = existing_asins
            config["keepa"] = keepa_cfg
            writes.append(
                (
                    "UPDATE topic SET source_config = %s::jsonb, updated_at = NOW() WHERE id = %s",
                    [json.dumps(config), topic_id],
                )
            )

    elif source == "tiktok_group":
        group_id = ref.get("group_id")
        if group_id:
            writes.append(
                (
                    "UPDATE tiktok_hashtag_group SET topic_id = %s WHERE id = %s",
                    [topic_id, group_id],
                )
            )
            config = load_topic_config(topic_id)
            tiktok_cfg = config.get("tiktok", {})
            group_ids = tiktok_cfg.get("group_ids", [])
            if group_id not in group_ids:
                group_ids.append(group_id)
            tiktok_cfg["group_ids"] = group_ids
            config["tiktok"] = tiktok_cfg
            writes.append(
                (
                    "UPDATE topic SET source_config = %s::jsonb, updated_at = NOW() WHERE id = %s",
                    [json.dumps(config), topic_id],
                )
            )

    elif source == "tiktok_book":
        group_ids = ref.get("group_ids", [])
        book_title = ref.get("book_title", alert["subject_title"])
        writes.append(
            (
                "UPDATE tiktok_book_mention SET topic_id = %s WHERE book_title = %s AND topic_id IS NULL",
                [topic_id, book_title],
            )
        )
        if group_ids:
            for gid in group_ids:
                writes.append(
                    (
                        "UPDATE tiktok_hashtag_group SET topic_id = %s WHERE id = %s AND topic_id IS NULL",
                        [topic_id, gid],
                    )
                )
            config = load_topic_config(topic_id)
            tiktok_cfg = config.get("tiktok", {})
            current_ids = tiktok_cfg.get("group_ids", [])
            for gid in group_ids:
                if gid not in current_ids:
                    current_ids.append(gid)
            tiktok_cfg["group_ids"] = current_ids
            config["tiktok"] = tiktok_cfg
            writes.append(
                (
                    "UPDATE topic SET source_config = %s::jsonb, updated_at = NOW() WHERE id = %s",
                    [json.dumps(config), topic_id],
                )
            )

    elif source == "instagram_group":
        group_id = ref.get("group_id")
        if group_id:
            writes.append(
                (
                    "UPDATE instagram_hashtag_group SET topic_id = %s WHERE id = %s",
                    [topic_id, group_id],
                )
            )
            config = load_topic_config(topic_id)
            ig_cfg = config.get("instagram", {})
            ig_group_ids = ig_cfg.get("group_ids", [])
            if group_id not in ig_group_ids:
                ig_group_ids.append(group_id)
            ig_cfg["group_ids"] = ig_group_ids
            config["instagram"] = ig_cfg
            writes.append(
                (
                    "UPDATE topic SET source_config = %s::jsonb, updated_at = NOW() WHERE id = %s",
                    [json.dumps(config), topic_id],
                )
            )

    writes.append(
        (
            """
        INSERT INTO topic_watchlist (topic_id, is_active, added_at)
        VALUES (%s, TRUE, NOW())
        ON CONFLICT (topic_id) DO UPDATE SET is_active = TRUE
        """,
            [topic_id],
        )
    )
    writes.append(
        (
            "UPDATE discovery_alert SET status = 'promoted', topic_id = %s, updated_at = NOW() WHERE id = %s",
            [topic_id, alert_id],
        )
    )
    return writes


def backfill_tiktok_signals(topic_id: int, group_ids: list):
    if not group_ids:
        return
    try:
        placeholders = ", ".join(["%s"] * len(group_ids))
        rows = execute_query(
            f"""
            SELECT snapshot_date,
                   SUM(post_count) as post_count,
                   AVG(avg_views)::real as avg_views,
                   SUM(unique_creators) as unique_creators
            FROM tiktok_hashtag_daily
            WHERE group_id IN ({placeholders})
            GROUP BY snapshot_date
            ORDER BY snapshot_date ASC
            """,
            group_ids,
        )
        for row in rows:
            for metric, col in [
                ("posts_per_day", "post_count"),
                ("avg_views", "avg_views"),
                ("unique_creators", "unique_creators"),
            ]:
                val = row.get(col)
                if val is None:
                    continue
                execute_write(
                    """
                    INSERT INTO signal_snapshot (topic_id, source, metric_name, snapshot_date, metric_value)
                    VALUES (%s, 'tiktok', %s, %s, %s)
                    ON CONFLICT DO NOTHING
                    """,
                    [topic_id, metric, row["snapshot_date"], float(val)],
                )
    except Exception:
        logger.warning(
            "Failed to backfill TikTok signals for topic %s", topic_id, exc_info=True
        )


def auto_promote_alert(alert_id: int) -> int | None:
    if not AUTO_PROMOTE_HIGH:
        logger.info("Auto-promote disabled, skipping alert %s", alert_id)
        return None

    rows = execute_query("SELECT * FROM discovery_alert WHERE id = %s", [alert_id])
    if not rows:
        logger.warning("Auto-promote: alert %s not found", alert_id)
        return None

    alert = dict(rows[0])

    if alert.get("status") != "new":
        logger.info(
            "Auto-promote: alert %s status=%s, skipping", alert_id, alert.get("status")
        )
        return None

    details = alert.get("details") or {}
    if isinstance(details, str):
        details = json.loads(details)
    if details.get("is_likely_promo"):
        logger.info(
            "Auto-promote: alert %s flagged as likely promo, skipping", alert_id
        )
        return None

    source = alert["source"]
    ref = alert["source_ref"]
    if isinstance(ref, str):
        ref = json.loads(ref)

    category = "Books" if alert.get("subject_type") == "book" else None

    from engine.topic_resolver import create_topic

    topic_result = create_topic(
        alert["subject_title"], category=category, return_meta=True
    )
    if isinstance(topic_result, tuple):
        topic_id, created_new = topic_result
    else:
        topic_id = topic_result
        created_new = False
    if not topic_id:
        logger.warning("Auto-promote: failed to create topic for alert %s", alert_id)
        return None

    writes = build_promote_writes(
        topic_id, alert_id, source, ref, alert, category=category
    )
    try:
        with get_cursor(commit=True) as cur:
            for sql, params in writes:
                cur.execute(sql, params)
    except Exception:
        logger.exception(
            "Auto-promote: transaction failed for alert %s, topic %s may be orphaned",
            alert_id,
            topic_id,
        )
        if created_new:
            try:
                execute_write("DELETE FROM topic WHERE id = %s", [topic_id])
            except Exception:
                logger.warning(
                    "Auto-promote: failed to clean up newly-created topic %s",
                    topic_id,
                    exc_info=True,
                )
        return None

    if source == "tiktok_group" and ref.get("group_id"):
        backfill_tiktok_signals(topic_id, [ref["group_id"]])
    elif source == "tiktok_book" and ref.get("group_ids"):
        backfill_tiktok_signals(topic_id, ref["group_ids"])

    resolve_log = None
    investigate_log = None
    try:
        log_dir = os.path.join(os.path.dirname(__file__), "..", "logs")
        os.makedirs(log_dir, exist_ok=True)
        resolve_log = open(os.path.join(log_dir, f"resolve_{topic_id}.log"), "a")
        investigate_log = open(
            os.path.join(log_dir, f"investigate_{topic_id}.log"), "a"
        )
        subprocess.Popen(
            [PYTHON, "-m", "scripts.resolve_sources", str(topic_id)],
            stdout=resolve_log,
            stderr=resolve_log,
        )
        subprocess.Popen(
            [PYTHON, "-m", "scripts.investigate", str(topic_id)],
            stdout=investigate_log,
            stderr=investigate_log,
        )
    except Exception:
        logger.warning(
            "Auto-promote: failed to spawn setup jobs for topic %s",
            topic_id,
            exc_info=True,
        )
    finally:
        for handle in (resolve_log, investigate_log):
            if handle is not None:
                try:
                    handle.close()
                except Exception:
                    logger.warning(
                        "Auto-promote: failed to close log handle for topic %s",
                        topic_id,
                        exc_info=True,
                    )

    logger.info(
        "Auto-promoted alert %s -> topic %s (%s)",
        alert_id,
        topic_id,
        alert["subject_title"],
    )
    return topic_id
