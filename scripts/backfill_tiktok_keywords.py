from __future__ import annotations

import argparse
import json
import logging
import time
from datetime import date, timedelta
from typing import Iterable

from db.connection import execute_query, execute_write
from scripts.common import UPSERT_SQL
from scripts.progress import emit_job_progress
from sources.social_helpers import classify_ensembledata_failure
from sources.tiktok import (
    aggregate_posts_by_date,
    bucket_posts_by_date,
    fetch_keyword_posts,
    filter_relevant_posts,
    get_top_posts,
)

logger = logging.getLogger(__name__)

MAX_REPAIR_DAYS_BACK = 30
REPAIR_SCOPES = {"tracked_topics", "existing_rows"}

_KEYWORD_DAILY_UPSERT_SQL = """
    INSERT INTO tiktok_keyword_daily
        (topic_id, keyword, post_count, total_views, total_likes,
         total_shares, total_comments, unique_creators, avg_views, avg_likes,
         snapshot_date, top_posts)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
    ON CONFLICT (topic_id, keyword, snapshot_date) DO UPDATE SET
        post_count      = EXCLUDED.post_count,
        total_views     = EXCLUDED.total_views,
        total_likes     = EXCLUDED.total_likes,
        total_shares    = EXCLUDED.total_shares,
        total_comments  = EXCLUDED.total_comments,
        unique_creators = EXCLUDED.unique_creators,
        avg_views       = EXCLUDED.avg_views,
        avg_likes       = EXCLUDED.avg_likes,
        top_posts       = EXCLUDED.top_posts,
        captured_at     = NOW()
"""


def _validated_days_back(days_back: int) -> int:
    if days_back < 1 or days_back > MAX_REPAIR_DAYS_BACK:
        raise ValueError(f"days_back must be between 1 and {MAX_REPAIR_DAYS_BACK}")
    return days_back


def _dedupe_ints(values: Iterable[int]) -> list[int]:
    ordered: list[int] = []
    seen: set[int] = set()
    for value in values:
        ivalue = int(value)
        if ivalue <= 0 or ivalue in seen:
            continue
        seen.add(ivalue)
        ordered.append(ivalue)
    return ordered


def _load_config_from_db(topic_id):
    rows = execute_query(
        "SELECT display_name, source_config FROM topic WHERE id = %s", [topic_id]
    )
    if not rows:
        return None
    topic = rows[0]
    sc = topic.get("source_config") or {}
    tiktok_cfg = dict(sc.get("tiktok", {}) or {})
    tiktok_cfg.setdefault("label", topic["display_name"])
    if tiktok_cfg.get("keywords"):
        return tiktok_cfg
    return {"keywords": [topic["display_name"]], "label": topic["display_name"]}


def _load_author_from_db(topic_id: int) -> str | None:
    rows = execute_query(
        """
        SELECT DISTINCT book_author
        FROM tiktok_book_mention
        WHERE topic_id = %s
          AND book_author IS NOT NULL
          AND book_author != ''
        """,
        [topic_id],
    )
    authors = [
        str(row.get("book_author") or "").strip()
        for row in rows
        if str(row.get("book_author") or "").strip()
    ]
    unique_authors = []
    seen: set[str] = set()
    for author in authors:
        if author in seen:
            continue
        seen.add(author)
        unique_authors.append(author)
    return unique_authors[0] if len(unique_authors) == 1 else None


def _existing_keyword_dates(
    topic_id: int,
    start_date: date,
) -> set[date]:
    rows = execute_query(
        """
        SELECT snapshot_date
        FROM tiktok_keyword_daily
        WHERE topic_id = %s
          AND snapshot_date >= %s
        ORDER BY snapshot_date ASC
        """,
        [topic_id, start_date],
    )
    return {row["snapshot_date"] for row in rows if row.get("snapshot_date")}


def _target_topic_ids(
    scope: str,
    topic_ids: list[int] | None = None,
    start_date: date | None = None,
) -> list[int]:
    explicit_ids = _dedupe_ints(topic_ids or [])
    if explicit_ids:
        return explicit_ids

    if scope == "existing_rows":
        rows = execute_query(
            """
            SELECT DISTINCT topic_id
            FROM tiktok_keyword_daily
            WHERE snapshot_date >= %s
            ORDER BY topic_id ASC
            """,
            [start_date],
        )
    elif scope == "tracked_topics":
        rows = execute_query(
            """
            SELECT t.id
            FROM topic t
            WHERE t.status IN ('active', 'watching')
              AND (
                EXISTS (
                    SELECT 1
                    FROM tiktok_keyword_daily d
                    WHERE d.topic_id = t.id
                      AND d.snapshot_date >= %s
                )
                OR t.source_config ? 'tiktok'
              )
            ORDER BY t.id ASC
            """,
            [start_date],
        )
    else:
        raise ValueError(f"Unsupported repair scope: {scope}")

    return _dedupe_ints(
        row["topic_id"] if "topic_id" in row else row["id"] for row in rows
    )


def _store_topic_day(
    topic_id: int,
    keyword_label: str,
    stats: dict[str, float | int],
    *,
    keywords: list[str],
    dt: date,
    day_top: list[dict[str, object]],
    dry_run: bool,
) -> None:
    meta = json.dumps(
        {"keywords": keywords, "source_api": "ensembledata_keyword_search"}
    )
    top_posts_json = json.dumps(day_top)

    if dry_run:
        return

    execute_write(
        UPSERT_SQL,
        (topic_id, "tiktok", "posts_per_day", float(stats["post_count"]), meta, dt),
    )
    execute_write(
        UPSERT_SQL,
        (
            topic_id,
            "tiktok",
            "avg_views",
            round(float(stats["avg_views"]), 2),
            meta,
            dt,
        ),
    )
    execute_write(
        UPSERT_SQL,
        (
            topic_id,
            "tiktok",
            "unique_creators",
            float(stats["unique_creators"]),
            meta,
            dt,
        ),
    )
    execute_write(
        _KEYWORD_DAILY_UPSERT_SQL,
        (
            topic_id,
            keyword_label,
            int(stats["post_count"]),
            int(stats["total_views"]),
            int(stats["total_likes"]),
            int(stats["total_shares"]),
            int(stats["total_comments"]),
            int(stats["unique_creators"]),
            float(stats["avg_views"]),
            float(stats["avg_likes"]),
            dt,
            top_posts_json,
        ),
    )


def _zero_stats() -> dict[str, int]:
    return {
        "post_count": 0,
        "total_views": 0,
        "total_likes": 0,
        "total_shares": 0,
        "total_comments": 0,
        "unique_creators": 0,
        "avg_views": 0,
        "avg_likes": 0,
    }


def repair_topic_keyword_rows(
    topic_id: int,
    cfg: dict[str, object],
    *,
    days_back: int = MAX_REPAIR_DAYS_BACK,
    dry_run: bool = False,
    today: date | None = None,
) -> dict[str, object]:
    days_back = _validated_days_back(days_back)
    today = today or date.today()
    start_date = today - timedelta(days=days_back - 1)

    keywords = [
        str(keyword).strip()
        for keyword in cfg.get("keywords", [])
        if str(keyword).strip()
    ]
    if not keywords:
        logger.warning("No TikTok keywords for topic %d", topic_id)
        return {
            "topic_id": topic_id,
            "fetched_posts": 0,
            "relevant_posts": 0,
            "days_written": 0,
            "days_zeroed": 0,
            "dry_run": dry_run,
        }

    title = str(cfg.get("label") or keywords[0]).strip()
    author = _load_author_from_db(topic_id)

    all_posts: list[dict] = []
    seen_ids: set[str] = set()
    successful_fetches = 0
    for keyword in keywords:
        logger.info("Searching TikTok for '%s'...", keyword)
        try:
            posts = fetch_keyword_posts(keyword, period="30")
        except Exception as exc:
            failure_status = classify_ensembledata_failure(exc)
            logger.error("  Failed for '%s' (%s): %s", keyword, failure_status, exc)
            time.sleep(1)
            continue

        successful_fetches += 1
        deduped = 0
        for post in posts:
            pid = str(post.get("id") or post.get("video_id") or "").strip()
            if pid and pid in seen_ids:
                continue
            if pid:
                seen_ids.add(pid)
            all_posts.append(post)
            deduped += 1
        logger.info("  '%s': %d posts (%d new)", keyword, len(posts), deduped)
        time.sleep(1)

    if successful_fetches == 0:
        logger.warning(
            "Skipping topic %d (%s): no successful TikTok keyword fetches; leaving stored rows unchanged",
            topic_id,
            title,
        )
        return {
            "topic_id": topic_id,
            "fetched_posts": 0,
            "relevant_posts": 0,
            "days_written": 0,
            "days_zeroed": 0,
            "dry_run": dry_run,
        }

    relevant_posts = filter_relevant_posts(all_posts, title, author)
    relevant_daily = {
        dt: stats
        for dt, stats in aggregate_posts_by_date(relevant_posts).items()
        if dt >= start_date
    }
    relevant_by_date = {
        dt: posts
        for dt, posts in bucket_posts_by_date(relevant_posts).items()
        if dt >= start_date
    }
    existing_dates = _existing_keyword_dates(topic_id, start_date)
    target_dates = sorted(set(relevant_daily) | existing_dates)

    days_written = 0
    days_zeroed = 0
    for dt in target_dates:
        stats = relevant_daily.get(dt)
        if stats is None:
            stats = _zero_stats()
            day_top: list[dict[str, object]] = []
            days_zeroed += 1
        else:
            day_top = get_top_posts(relevant_by_date.get(dt, []), n=3)
            days_written += 1

        _store_topic_day(
            topic_id,
            title,
            stats,
            keywords=keywords,
            dt=dt,
            day_top=day_top,
            dry_run=dry_run,
        )

    logger.info(
        "%s topic %d (%s): fetched=%d relevant=%d write_days=%d zero_days=%d",
        "Dry-run repair for" if dry_run else "Repaired",
        topic_id,
        title,
        len(all_posts),
        len(relevant_posts),
        days_written,
        days_zeroed,
    )
    return {
        "topic_id": topic_id,
        "fetched_posts": len(all_posts),
        "relevant_posts": len(relevant_posts),
        "days_written": days_written,
        "days_zeroed": days_zeroed,
        "dry_run": dry_run,
    }


def backfill_topic(
    topic_id: int,
    cfg: dict[str, object],
    *,
    days_back: int = MAX_REPAIR_DAYS_BACK,
    dry_run: bool = False,
    today: date | None = None,
) -> int:
    summary = repair_topic_keyword_rows(
        topic_id,
        cfg,
        days_back=days_back,
        dry_run=dry_run,
        today=today,
    )
    return int(summary["days_written"]) + int(summary["days_zeroed"])


def repair_topics(
    *,
    scope: str = "tracked_topics",
    topic_ids: list[int] | None = None,
    days_back: int = MAX_REPAIR_DAYS_BACK,
    dry_run: bool = True,
    today: date | None = None,
) -> dict[str, int | bool]:
    days_back = _validated_days_back(days_back)
    today = today or date.today()
    start_date = today - timedelta(days=days_back - 1)
    candidate_ids = _target_topic_ids(scope, topic_ids=topic_ids, start_date=start_date)

    emit_job_progress(
        stage="Repairing TikTok keyword topic signals",
        progress_current=0,
        progress_total=len(candidate_ids),
        message=f"Preparing {len(candidate_ids)} topic repairs",
    )

    summary = {
        "topics_scanned": len(candidate_ids),
        "topics_repaired": 0,
        "topics_failed": 0,
        "days_written": 0,
        "days_zeroed": 0,
        "dry_run": dry_run,
    }

    for idx, topic_id in enumerate(candidate_ids, start=1):
        cfg = _load_config_from_db(topic_id)
        if not cfg:
            logger.warning("Topic %d not found, skipping", topic_id)
            summary["topics_failed"] += 1
            emit_job_progress(
                stage="Repairing TikTok keyword topic signals",
                progress_current=idx,
                progress_total=len(candidate_ids),
                message=f"Skipped missing topic {topic_id}",
            )
            continue

        try:
            result = repair_topic_keyword_rows(
                topic_id,
                cfg,
                days_back=days_back,
                dry_run=dry_run,
                today=today,
            )
        except Exception:
            logger.exception("TikTok keyword repair failed for topic %d", topic_id)
            summary["topics_failed"] += 1
            emit_job_progress(
                stage="Repairing TikTok keyword topic signals",
                progress_current=idx,
                progress_total=len(candidate_ids),
                message=f"Failed topic {topic_id}",
            )
            continue

        if int(result["days_written"]) or int(result["days_zeroed"]):
            summary["topics_repaired"] += 1
        summary["days_written"] += int(result["days_written"])
        summary["days_zeroed"] += int(result["days_zeroed"])
        emit_job_progress(
            stage="Repairing TikTok keyword topic signals",
            progress_current=idx,
            progress_total=len(candidate_ids),
            message=f"Processed topic {topic_id}",
        )

    logger.info("TikTok keyword repair summary: %s", summary)
    return summary


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Backfill TikTok keyword search activity via EnsembleData API"
    )
    parser.add_argument("--topic-id", type=int, help="Single topic ID")
    parser.add_argument(
        "--config-json", type=str, help="JSON config override (e.g. from source_config)"
    )
    parser.add_argument(
        "--days-back",
        type=int,
        default=MAX_REPAIR_DAYS_BACK,
        help=f"Number of recent days to repair/backfill (1-{MAX_REPAIR_DAYS_BACK})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch and compute repairs without writing to the database",
    )
    parser.add_argument(
        "--repair-batch",
        action="store_true",
        help="Repair multiple topics in one run",
    )
    parser.add_argument(
        "--scope",
        choices=sorted(REPAIR_SCOPES),
        default="tracked_topics",
        help="Batch topic selection strategy",
    )
    parser.add_argument(
        "--topic-ids",
        nargs="*",
        type=int,
        help="Explicit topic IDs to repair; overrides scope when provided",
    )
    args = parser.parse_args()

    if args.repair_batch:
        summary = repair_topics(
            scope=args.scope,
            topic_ids=args.topic_ids,
            days_back=args.days_back,
            dry_run=args.dry_run,
        )
        print(json.dumps(summary, sort_keys=True))
        return

    if args.topic_id is None:
        parser.error("--topic-id is required unless --repair-batch is used")

    if args.config_json:
        cfg = json.loads(args.config_json)
    else:
        cfg = _load_config_from_db(args.topic_id)
        if not cfg:
            print(f"Topic {args.topic_id} not found")
            raise SystemExit(1)

    label = cfg.get("label", f"Topic {args.topic_id}")
    print(f"\n--- {label} (topic {args.topic_id}) ---")
    count = backfill_topic(
        args.topic_id,
        cfg,
        days_back=args.days_back,
        dry_run=args.dry_run,
    )
    print(f"  Stored {count} data points")


if __name__ == "__main__":
    main()
