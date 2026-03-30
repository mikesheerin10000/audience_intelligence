import json
import logging
import os
import re
import subprocess
import sys

from db.connection import execute_query, execute_write, get_cursor
from engine.book_match import build_book_query_candidates

logger = logging.getLogger(__name__)

AUTO_PROMOTE_HIGH = os.getenv("AUTO_PROMOTE_HIGH", "1") != "0"
PYTHON = sys.executable
_REDDIT_SUBREDDIT_RE = re.compile(r"^[A-Za-z0-9_]{3,32}$")


def load_topic_config(topic_id: int) -> dict:
    existing = execute_query(
        "SELECT source_config FROM topic WHERE id = %s", [topic_id]
    )
    if existing and existing[0].get("source_config"):
        raw = existing[0]["source_config"]
        return raw if isinstance(raw, dict) else json.loads(raw)
    return {}


def _normalize_alert_dict(value) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _append_unique_strings(existing: list[str], additions: list[str]) -> list[str]:
    merged = list(existing)
    seen = {item for item in merged if isinstance(item, str) and item.strip()}
    for item in additions:
        if isinstance(item, str) and item.strip() and item not in seen:
            merged.append(item)
            seen.add(item)
    return merged


def _sanitize_reddit_subreddit(value) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or cleaned.lower().startswith("u_"):
        return None
    if not _REDDIT_SUBREDDIT_RE.fullmatch(cleaned):
        return None
    return cleaned


def _seed_reddit_config(config: dict, alert: dict) -> bool:
    corroboration = _normalize_alert_dict(alert.get("corroboration"))
    reddit = corroboration.get("reddit")
    if not isinstance(reddit, dict):
        return False

    raw_subreddits = reddit.get("subreddits")
    if not isinstance(raw_subreddits, list):
        return False

    broader = []
    for value in raw_subreddits:
        cleaned = _sanitize_reddit_subreddit(value)
        if cleaned and cleaned not in broader:
            broader.append(cleaned)
    if not broader:
        return False

    keywords = build_book_query_candidates(
        alert.get("subject_title"),
        alert.get("subject_author"),
    )
    if not keywords:
        return False

    reddit_cfg = config.get("reddit", {})
    if not isinstance(reddit_cfg, dict):
        reddit_cfg = {}

    existing_broader = reddit_cfg.get("broader", [])
    if not isinstance(existing_broader, list):
        existing_broader = []
    existing_keywords = reddit_cfg.get("keywords", [])
    if not isinstance(existing_keywords, list):
        existing_keywords = []

    merged_broader = _append_unique_strings(existing_broader, broader)
    merged_keywords = _append_unique_strings(existing_keywords, keywords)
    if merged_broader == existing_broader and merged_keywords == existing_keywords:
        return False

    reddit_cfg["broader"] = merged_broader
    reddit_cfg["keywords"] = merged_keywords
    config["reddit"] = reddit_cfg
    return True


def build_promote_writes(
    topic_id: int,
    alert_id: int,
    source: str,
    ref: dict,
    alert: dict,
    category: str | None = None,
) -> list[tuple[str, list | None]]:
    writes: list[tuple[str, list | None]] = []
    config: dict | None = None
    config_changed = False

    def ensure_config() -> dict:
        nonlocal config
        if config is None:
            config = load_topic_config(topic_id)
        return config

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
            config = ensure_config()
            keepa_cfg = config.get("keepa", {})
            existing_asins = keepa_cfg.get("asins", {})
            if isinstance(existing_asins, list):
                existing_asins = {a: "" for a in existing_asins}
            elif not isinstance(existing_asins, dict):
                existing_asins = {}
            existing_asins[asin] = alert["subject_title"]
            keepa_cfg["asins"] = existing_asins
            config["keepa"] = keepa_cfg
            config_changed = True

    elif source == "tiktok_group":
        group_id = ref.get("group_id")
        if group_id:
            writes.append(
                (
                    "UPDATE tiktok_hashtag_group SET topic_id = %s WHERE id = %s",
                    [topic_id, group_id],
                )
            )
            config = ensure_config()
            tiktok_cfg = config.get("tiktok", {})
            group_ids = tiktok_cfg.get("group_ids", [])
            if group_id not in group_ids:
                group_ids.append(group_id)
            tiktok_cfg["group_ids"] = group_ids
            config["tiktok"] = tiktok_cfg
            config_changed = True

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
            config = ensure_config()
            tiktok_cfg = config.get("tiktok", {})
            current_ids = tiktok_cfg.get("group_ids", [])
            for gid in group_ids:
                if gid not in current_ids:
                    current_ids.append(gid)
            tiktok_cfg["group_ids"] = current_ids
            config["tiktok"] = tiktok_cfg
            config_changed = True

    elif source == "instagram_group":
        group_id = ref.get("group_id")
        if group_id:
            writes.append(
                (
                    "UPDATE instagram_hashtag_group SET topic_id = %s WHERE id = %s",
                    [topic_id, group_id],
                )
            )
            config = ensure_config()
            ig_cfg = config.get("instagram", {})
            ig_group_ids = ig_cfg.get("group_ids", [])
            if group_id not in ig_group_ids:
                ig_group_ids.append(group_id)
            ig_cfg["group_ids"] = ig_group_ids
            config["instagram"] = ig_cfg
            config_changed = True

    alert_corroboration = _normalize_alert_dict(alert.get("corroboration"))
    if (
        source in {"kindle", "tiktok_book"}
        and isinstance(alert_corroboration.get("reddit"), dict)
        and _seed_reddit_config(ensure_config(), alert)
    ):
        config_changed = True

    if config_changed and config is not None:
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


def backfill_tiktok_book_signals(topic_id: int, book_title: str, group_ids: list):
    if not group_ids or not book_title:
        return
    try:
        placeholders = ", ".join(["%s"] * len(group_ids))
        rows = execute_query(
            f"""
            SELECT post_date AS snapshot_date,
                   COUNT(*) AS post_count,
                   AVG(play_count)::real AS avg_views,
                   COUNT(
                       DISTINCT COALESCE(NULLIF(author_id, ''), NULLIF(author_name, ''))
                   ) AS unique_creators
            FROM tiktok_post
            WHERE book_title = %s
              AND group_id IN ({placeholders})
            GROUP BY post_date
            ORDER BY post_date ASC
            """,
            [book_title, *group_ids],
        )
        metadata = json.dumps(
            {
                "book_title": book_title,
                "group_ids": group_ids,
                "source_api": "tiktok_book_mentions",
            }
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
                    INSERT INTO signal_snapshot (
                        topic_id, source, metric_name, metric_value, metadata, snapshot_date
                    )
                    VALUES (%s, 'tiktok', %s, %s, %s::jsonb, %s)
                    ON CONFLICT (topic_id, source, metric_name, snapshot_date)
                    DO UPDATE SET
                        metric_value = EXCLUDED.metric_value,
                        metadata = EXCLUDED.metadata,
                        captured_at = NOW()
                    """,
                    [topic_id, metric, float(val), metadata, row["snapshot_date"]],
                )
    except Exception:
        logger.warning(
            "Failed to backfill TikTok book signals for topic %s",
            topic_id,
            exc_info=True,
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
        backfill_tiktok_book_signals(
            topic_id,
            ref.get("book_title") or alert.get("subject_title") or "",
            ref["group_ids"],
        )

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
