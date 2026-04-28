import argparse
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from config import settings
from db.app_config import (
    clear_kindle_keepa_resume_state,
    count_tracked_kindle_rows,
    ensure_app_config_table,
    get_json_config,
    get_kindle_keepa_resume_state,
    record_kindle_keepa_success,
    record_nightly_job_success,
    set_json_config,
)
from db.connection import execute_query, execute_write
from engine import cross_platform, topic_resolver
from scripts.scan_kindle_categories import (
    get_tracked_categories,
    run_shared_kindle_scan,
)
from sources.ao3 import AO3Source
from sources.arctic_shift import ArcticShiftSource
from sources.base import DiscoveryResult, MetricResult
from sources.bluesky import BlueskySource
from sources.goodreads import GoodreadsSource
from sources.google_books import GoogleBooksSource
from sources.google_trends import GoogleTrendsSource
from sources.instagram import InstagramSource
from sources.keepa_bsr import KeepaBsrSource
from sources.kindle import KindleSource
from sources.openlibrary import OpenLibrarySource
from sources.reddit import RedditSource
from sources.threads import ThreadsSource
from sources.tiktok import TikTokSource
from sources.tmdb import TMDBSource
from sources.tumblr import TumblrSource
from sources.wikipedia import WikipediaSource

logger = logging.getLogger(__name__)

PIPELINE_CHECKPOINT_PREFIX = "daily_pipeline_checkpoint"
PIPELINE_MODES = {"full", "quick", "discovery", "refresh"}
PIPELINE_PHASE_ORDER = [
    "kindle",
    "google_trends",
    "reddit",
    "tiktok",
    "instagram",
    "topic_resolution",
    "measurement",
    "scoring",
    "triage",
]

CONFIG_GATED_MEASUREMENT_SOURCES: dict[str, tuple[str, ...]] = {
    "ao3": ("ao3",),
    "goodreads": ("goodreads",),
    "keepa": ("keepa",),
    "threads": ("threads",),
    "wikipedia": ("wikipedia",),
    "bluesky": ("bluesky",),
    "tumblr": ("tumblr",),
    "openlibrary": ("openlibrary",),
    "arctic_shift": ("arctic_shift", "reddit"),
    "tmdb": ("tmdb",),
    "google_books": ("google_books",),
}

TRACKED_MEASUREMENT_SOURCE_SQL: dict[str, str] = {
    "kindle": """
        SELECT DISTINCT topic_id
        FROM kindle_category
        WHERE tracked = TRUE
          AND topic_id = ANY(%s)
    """,
    "reddit": """
        SELECT DISTINCT topic_id
        FROM reddit_community
        WHERE tracked = TRUE
          AND topic_id = ANY(%s)
    """,
    "tiktok": """
        SELECT DISTINCT topic_id
        FROM tiktok_hashtag_group
        WHERE tracked = TRUE
          AND topic_id = ANY(%s)
    """,
    "instagram": """
        SELECT DISTINCT topic_id
        FROM instagram_hashtag_group
        WHERE tracked = TRUE
          AND topic_id = ANY(%s)
    """,
}


def get_topics_with_signals():
    rows = execute_query(
        """
        SELECT DISTINCT t.id, t.slug, t.display_name, t.aliases, t.category,
               t.subcategory, t.tags, t.status, t.source_config
        FROM topic t
        JOIN signal_snapshot ss ON ss.topic_id = t.id
        WHERE t.status IN ('active', 'watching')
        ORDER BY t.id
        """
    )
    return [dict(row) for row in rows]


def get_watchlist_topics_with_signals():
    rows = execute_query(
        """
        SELECT DISTINCT t.id, t.slug, t.display_name, t.aliases, t.category,
               t.subcategory, t.tags, t.status, t.source_config
        FROM topic t
        JOIN topic_watchlist tw ON tw.topic_id = t.id
        JOIN signal_snapshot ss ON ss.topic_id = t.id
        WHERE tw.is_active = TRUE
          AND t.status IN ('active', 'watching')
        ORDER BY t.id
        """
    )
    return [dict(row) for row in rows]


def _utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _resolve_pipeline_mode(mode: str | None = None, *, quick: bool = False) -> str:
    if quick:
        return "quick"
    normalized = (mode or "full").strip().lower()
    if normalized not in PIPELINE_MODES:
        raise ValueError(f"Unsupported pipeline mode: {mode!r}")
    return normalized


def _checkpoint_key(target_date: date, mode: str) -> str:
    return f"{PIPELINE_CHECKPOINT_PREFIX}:{target_date.isoformat()}:{mode}"


def _has_meaningful_topic_source_value(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return True
    if isinstance(value, list):
        return any(_has_meaningful_topic_source_value(item) for item in value)
    if isinstance(value, dict):
        return any(_has_meaningful_topic_source_value(item) for item in value.values())
    return False


def _topic_has_source_config(topic: dict[str, Any], *source_keys: str) -> bool:
    source_config = topic.get("source_config")
    if not isinstance(source_config, dict):
        return False
    return any(
        _has_meaningful_topic_source_value(source_config.get(source_key))
        for source_key in source_keys
    )


def _tracked_topic_ids_for_measurement(
    topic_ids: list[int], source_key: str
) -> set[int]:
    sql = TRACKED_MEASUREMENT_SOURCE_SQL.get(source_key)
    if not sql or not topic_ids:
        return set()
    rows = execute_query(sql, [topic_ids])
    return {int(row["topic_id"]) for row in rows if row.get("topic_id") is not None}


def _build_measurement_eligibility(
    active_topics: list[dict[str, Any]],
) -> dict[str, set[int]]:
    topic_ids = [
        int(topic["id"]) for topic in active_topics if topic.get("id") is not None
    ]
    return {
        source_key: _tracked_topic_ids_for_measurement(topic_ids, source_key)
        for source_key in TRACKED_MEASUREMENT_SOURCE_SQL
    }


def _source_enabled_for_topic(
    topic: dict[str, Any],
    source_key: str,
    tracked_topics_by_source: dict[str, set[int]],
) -> bool:
    topic_id = topic.get("id")
    tracked_topic_ids = tracked_topics_by_source.get(source_key)
    if tracked_topic_ids is not None:
        return topic_id in tracked_topic_ids

    required_config_keys = CONFIG_GATED_MEASUREMENT_SOURCES.get(source_key)
    if required_config_keys:
        return _topic_has_source_config(topic, *required_config_keys)

    return True


def _eligible_measurement_sources_for_topic(
    topic: dict[str, Any],
    source_entries: list[tuple[str, Any]],
    tracked_topics_by_source: dict[str, set[int]],
) -> list[tuple[str, Any]]:
    return [
        (source_key, source)
        for source_key, source in source_entries
        if _source_enabled_for_topic(topic, source_key, tracked_topics_by_source)
    ]


def _selected_phases_for_mode(mode: str) -> set[str]:
    if mode == "full":
        return set(PIPELINE_PHASE_ORDER)
    if mode == "quick":
        return {"measurement", "scoring", "triage"}
    if mode == "discovery":
        return {"google_trends", "reddit", "topic_resolution"}
    if mode == "refresh":
        return {"measurement", "scoring", "triage"}
    raise ValueError(f"Unsupported pipeline mode: {mode!r}")


def _fresh_results(target_date: date, mode: str) -> dict[str, Any]:
    selected_phases = _selected_phases_for_mode(mode)
    results: dict[str, Any] = {
        "target_date": str(target_date),
        "mode": mode,
        "kindle": {"status": "pending"},
        "google_trends": {"status": "pending"},
        "reddit": {"status": "pending"},
        "tiktok": {"status": "pending"},
        "instagram": {"status": "pending"},
        "topic_resolution": {"status": "pending"},
        "measurement": {"status": "pending"},
        "scoring": {"status": "pending"},
        "triage": {"status": "pending"},
    }
    for key in PIPELINE_PHASE_ORDER:
        if key in selected_phases:
            continue
        if mode == "quick":
            results[key] = {"status": "skipped_quick_mode", "reason": "quick_mode"}
        else:
            results[key] = {"status": "skipped", "reason": f"mode={mode}"}
    return results


def _merge_results(
    defaults: dict[str, Any], restored: dict[str, Any] | None
) -> dict[str, Any]:
    if not isinstance(restored, dict):
        return defaults

    merged = dict(defaults)
    for key, value in restored.items():
        if key in {"target_date", "mode"}:
            continue
        if key in defaults:
            merged[key] = value
    return merged


def _save_checkpoint(
    checkpoint_key: str,
    checkpoint: dict[str, Any],
    results: dict[str, Any],
    status: str,
) -> None:
    checkpoint["results"] = results
    checkpoint["status"] = status
    checkpoint["updated_at"] = _utc_now_iso()
    try:
        set_json_config(checkpoint_key, checkpoint)
    except Exception:
        logger.exception("Failed to persist checkpoint key '%s'", checkpoint_key)


def _cleanup_old_checkpoints(retention_days: int = 45) -> int:
    ensure_app_config_table()
    cutoff_date = date.today() - timedelta(days=retention_days)
    rows = execute_query(
        """
        SELECT config_key
        FROM app_config
        WHERE config_key LIKE %s
        """,
        [f"{PIPELINE_CHECKPOINT_PREFIX}:%"],
    )
    stale_keys: list[str] = []
    for row in rows:
        key = str(row.get("config_key") or "")
        parts = key.split(":")
        if len(parts) < 3:
            continue
        date_part = parts[1]
        try:
            checkpoint_date = datetime.strptime(date_part, "%Y-%m-%d").date()
        except ValueError:
            continue
        if checkpoint_date < cutoff_date:
            stale_keys.append(key)

    if stale_keys:
        execute_write(
            "DELETE FROM app_config WHERE config_key = ANY(%s)",
            [stale_keys],
        )

    return len(stale_keys)


def _final_pipeline_status(results: dict[str, Any]) -> str:
    statuses = [
        (results.get(phase) or {}).get("status") for phase in PIPELINE_PHASE_ORDER
    ]
    if any(status == "error" for status in statuses):
        return "complete_with_errors"
    if all(status in {"ok", "skipped", "skipped_quick_mode"} for status in statuses):
        return "complete"
    return "partial"


def _mark_kindle_keepa_success_if_present(source: str) -> None:
    scan_date = date.today()
    tracked_rows = count_tracked_kindle_rows(scan_date)
    if tracked_rows <= 0:
        logger.warning(
            "Keepa phase succeeded but found 0 tracked kindle_ranking rows for %s",
            scan_date,
        )
        return
    record_kindle_keepa_success(
        scan_date=scan_date,
        source=source,
        metadata={"tracked_rows_for_date": tracked_rows},
    )
    logger.info(
        "Recorded Keepa success checkpoint for %s (%d tracked rows)",
        scan_date,
        tracked_rows,
    )


def run_kindle_discovery_phase() -> dict[str, Any]:
    resume_state = get_kindle_keepa_resume_state()
    categories = (
        resume_state.get("remaining_categories")
        if resume_state
        else get_tracked_categories()
    )
    top_n = (
        int(resume_state.get("top_n", settings.KINDLE_BESTSELLER_LIMIT))
        if resume_state
        else settings.KINDLE_BESTSELLER_LIMIT
    )
    today_only = bool(resume_state.get("today_only", False)) if resume_state else False
    force = bool(resume_state.get("force", False)) if resume_state else False
    summary = run_shared_kindle_scan(
        categories,
        top_n=top_n,
        today_only=today_only,
        force=force,
        progress_sender=None,
    )
    if summary.get("status") == "ok":
        resume_scan_date = None
        if resume_state:
            raw_scan_date = resume_state.get("scan_date")
            if isinstance(raw_scan_date, str):
                try:
                    resume_scan_date = date.fromisoformat(raw_scan_date)
                except ValueError:
                    logger.warning(
                        "Ignoring invalid Kindle resume scan_date=%r during cleanup",
                        raw_scan_date,
                    )
        clear_kindle_keepa_resume_state(resume_scan_date)
    return summary


def run_google_trends_discovery_phase() -> dict[str, Any]:
    gt_source = GoogleTrendsSource()
    gt_discoveries = gt_source.discover()
    store_discoveries(gt_discoveries)
    return {"count": len(gt_discoveries)}


def run_reddit_discovery_phase() -> dict[str, Any]:
    reddit_source = RedditSource()
    reddit_discoveries = reddit_source.discover()
    store_discoveries(reddit_discoveries)
    return {"count": len(reddit_discoveries)}


def run_tiktok_discovery_phase(target_date: date | None = None) -> dict[str, Any]:
    if target_date is None:
        target_date = date.today()
    tiktok_source = TikTokSource()
    tiktok_discoveries = tiktok_source.discover()
    store_discoveries(tiktok_discoveries)
    from engine.tiktok_book_detector import detect_spiking_books

    spiking_books = detect_spiking_books(as_of_date=target_date, store_alerts=True)
    return {"count": len(tiktok_discoveries), "book_alerts": len(spiking_books)}


def run_instagram_discovery_phase(ig_mode: str) -> dict[str, Any]:
    ig_source = InstagramSource(mode=ig_mode)
    ig_discoveries = ig_source.discover()
    store_discoveries(ig_discoveries)
    return {"count": len(ig_discoveries)}


def run_topic_resolution_phase() -> dict[str, Any]:
    resolved = topic_resolver.resolve_all_pending()
    resolved_count = (
        resolved if isinstance(resolved, int) else len(resolved) if resolved else 0
    )
    return {"resolved": resolved_count}


def _measure_topics(active_topics: list[dict[str, Any]]) -> dict[str, Any]:
    tracked_topics_by_source = _build_measurement_eligibility(active_topics)

    # Sources grouped by concurrency safety:
    # - rate_limited: share API quotas, run one-topic-at-a-time
    # - fast: DB-only or generous APIs, safe to parallelize across topics
    rate_limited_sources = [
        ("google_trends", GoogleTrendsSource()),
        ("reddit", RedditSource()),
        ("ao3", AO3Source()),
        ("goodreads", GoodreadsSource()),
        ("keepa", KeepaBsrSource()),
        ("threads", ThreadsSource()),
    ]
    fast_sources = [
        ("kindle", KindleSource()),
        ("wikipedia", WikipediaSource()),
        ("bluesky", BlueskySource()),
        ("tumblr", TumblrSource()),
        ("openlibrary", OpenLibrarySource()),
        ("tiktok", TikTokSource()),
        ("instagram", InstagramSource()),
        ("arctic_shift", ArcticShiftSource()),
        ("tmdb", TMDBSource()),
        ("google_books", GoogleBooksSource()),
    ]
    total_metrics = 0
    measured_topic_ids: set[int] = set()

    def measure_topic(topic, source_entries):
        topic_id = topic["id"]
        topic_slug = topic["slug"]
        aliases = topic.get("aliases") or []
        count = 0
        for _, source in source_entries:
            source_name = source.__class__.__name__
            try:
                metrics = source.measure(topic_id, topic_slug, aliases)
                if metrics:
                    store_metrics(metrics)
                    count += len(metrics)
            except Exception:
                logger.exception(
                    "Measurement failed for topic %s on %s",
                    topic_slug,
                    source_name,
                )
        return count

    # Run rate-limited sources sequentially per topic
    for topic in active_topics:
        eligible_sources = _eligible_measurement_sources_for_topic(
            topic,
            rate_limited_sources,
            tracked_topics_by_source,
        )
        if eligible_sources:
            measured_topic_ids.add(int(topic["id"]))
            total_metrics += measure_topic(topic, eligible_sources)

    # Run fast sources in parallel across topics (max 4 threads)
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {
            executor.submit(
                measure_topic,
                topic,
                eligible_sources,
            ): topic
            for topic in active_topics
            if (
                eligible_sources := _eligible_measurement_sources_for_topic(
                    topic,
                    fast_sources,
                    tracked_topics_by_source,
                )
            )
        }
        measured_topic_ids.update(
            int(topic["id"])
            for topic in futures.values()
            if topic.get("id") is not None
        )
        for future in as_completed(futures):
            topic = futures[future]
            try:
                total_metrics += future.result()
            except Exception:
                logger.exception(
                    "Parallel measurement failed for topic %s",
                    topic.get("slug", "?"),
                )

    return {
        "topics_considered": len(active_topics),
        "topics_measured": len(measured_topic_ids),
        "metrics_stored": total_metrics,
    }


def run_measurement_phase(existing_signals_only: bool) -> dict[str, Any]:
    if existing_signals_only:
        active_topics = get_topics_with_signals()
        logger.info(
            "Signal-only measurement mode: measuring %d topics with existing signals",
            len(active_topics),
        )
    else:
        active_topics = get_active_topics()

    return _measure_topics(active_topics)


def run_refresh_measurement_phase() -> dict[str, Any]:
    active_topics = get_watchlist_topics_with_signals()
    logger.info(
        "Refresh measurement mode: measuring %d active watchlist topics "
        "with existing signals",
        len(active_topics),
    )
    return _measure_topics(active_topics)


def run_scoring_phase(
    target_date: date,
    checkpoint_key: str | None = None,
    checkpoint: dict[str, Any] | None = None,
    results: dict[str, Any] | None = None,
) -> dict[str, Any]:
    progress_callback = None
    if checkpoint_key is not None and checkpoint is not None and results is not None:

        def progress_callback(progress: dict[str, Any]) -> None:
            results["scoring"] = {"status": "running", **progress}
            _save_checkpoint(checkpoint_key, checkpoint, results, status="running")

    scores = cross_platform.run_daily_scoring(
        target_date,
        progress_callback=progress_callback,
    )
    return {"topics_scored": len(scores)}


def run_triage_phase() -> dict[str, Any]:
    from engine.triage import triage_pending_alerts

    counts = triage_pending_alerts(days_back=30)
    return {"triaged": counts}


def _run_phase(
    phase_key: str,
    phase_label: str,
    results: dict[str, Any],
    checkpoint_key: str,
    checkpoint: dict[str, Any],
    phase_fn: Callable[[], dict[str, Any]],
    on_success: Callable[[dict[str, Any]], None] | None = None,
) -> None:
    current_status = (results.get(phase_key) or {}).get("status")
    if current_status in {"ok", "skipped", "skipped_quick_mode"}:
        logger.info(
            "%s skipped (checkpoint status=%s)",
            phase_label,
            current_status,
        )
        return

    step_start = time.time()
    logger.info("%s", phase_label)
    results[phase_key] = {"status": "running"}
    _save_checkpoint(checkpoint_key, checkpoint, results, status="running")

    try:
        payload = phase_fn() or {}
        elapsed = time.time() - step_start
        phase_result = {"status": "ok", "elapsed_sec": round(elapsed, 2)}
        if isinstance(payload, dict):
            phase_result.update(payload)
        results[phase_key] = phase_result
        if on_success and phase_result.get("status") == "ok":
            try:
                on_success(phase_result)
            except Exception:
                # Best-effort hooks (e.g. freshness markers) should not fail the main phase.
                phase_result["warning"] = "post_success_hook_failed"
                logger.exception("Post-success hook failed for phase '%s'", phase_key)
        logger.info("%s complete in %.1fs", phase_label, elapsed)
    except Exception:
        logger.exception("%s failed", phase_label)
        results[phase_key] = {"status": "error"}

    _save_checkpoint(checkpoint_key, checkpoint, results, status="running")


def run_daily_pipeline(target_date=None, quick=False, force=False, mode=None):
    target_date = target_date or date.today()
    pipeline_start = time.time()
    mode = _resolve_pipeline_mode(mode, quick=quick)
    checkpoint_key = _checkpoint_key(target_date, mode)

    logger.info("Starting %s pipeline for %s", mode, target_date)

    restored = get_json_config(checkpoint_key)
    if force:
        if restored:
            logger.info(
                "Force mode enabled; ignoring existing checkpoint '%s'",
                checkpoint_key,
            )
        restored = None

    checkpoint = restored if isinstance(restored, dict) else {}
    if checkpoint:
        logger.info("Resuming pipeline from checkpoint '%s'", checkpoint_key)

    checkpoint["target_date"] = str(target_date)
    checkpoint["mode"] = mode
    checkpoint.setdefault("started_at", _utc_now_iso())

    defaults = _fresh_results(target_date, mode)
    results = _merge_results(defaults, checkpoint.get("results"))
    _save_checkpoint(checkpoint_key, checkpoint, results, status="running")

    _run_phase(
        "kindle",
        "Step 1: Kindle discovery",
        results,
        checkpoint_key,
        checkpoint,
        run_kindle_discovery_phase,
        on_success=lambda _: _mark_kindle_keepa_success_if_present(
            "jobs.daily_discovery"
        ),
    )
    _run_phase(
        "google_trends",
        "Step 2: Google Trends discovery",
        results,
        checkpoint_key,
        checkpoint,
        run_google_trends_discovery_phase,
    )
    _run_phase(
        "reddit",
        "Step 3: Reddit discovery",
        results,
        checkpoint_key,
        checkpoint,
        run_reddit_discovery_phase,
    )
    _run_phase(
        "tiktok",
        "Step 3b: TikTok discovery",
        results,
        checkpoint_key,
        checkpoint,
        lambda: run_tiktok_discovery_phase(target_date=target_date),
    )

    ig_mode = settings.INSTAGRAM_MODE
    if ig_mode != "disabled":
        _run_phase(
            "instagram",
            f"Step 3c: Instagram discovery (mode={ig_mode})",
            results,
            checkpoint_key,
            checkpoint,
            lambda: run_instagram_discovery_phase(ig_mode),
        )
    else:
        logger.info("Step 3c: Instagram discovery disabled")
        current_status = (results.get("instagram") or {}).get("status")
        if current_status not in {"ok", "skipped", "skipped_quick_mode"}:
            results["instagram"] = {"status": "skipped", "reason": "disabled"}
            _save_checkpoint(checkpoint_key, checkpoint, results, status="running")

    _run_phase(
        "topic_resolution",
        "Step 4: Topic resolution",
        results,
        checkpoint_key,
        checkpoint,
        run_topic_resolution_phase,
    )

    _run_phase(
        "measurement",
        "Step 5: Measurement pass",
        results,
        checkpoint_key,
        checkpoint,
        (
            run_refresh_measurement_phase
            if mode == "refresh"
            else lambda: run_measurement_phase(existing_signals_only=mode == "quick")
        ),
    )
    _run_phase(
        "scoring",
        "Step 6: Daily scoring",
        results,
        checkpoint_key,
        checkpoint,
        lambda: run_scoring_phase(
            target_date=target_date,
            checkpoint_key=checkpoint_key,
            checkpoint=checkpoint,
            results=results,
        ),
    )
    _run_phase(
        "triage",
        "Step 7: Alert triage",
        results,
        checkpoint_key,
        checkpoint,
        run_triage_phase,
    )

    total_elapsed = time.time() - pipeline_start
    results["total_elapsed_sec"] = round(total_elapsed, 2)
    final_status = _final_pipeline_status(results)
    checkpoint["finished_at"] = _utc_now_iso()
    _save_checkpoint(checkpoint_key, checkpoint, results, status=final_status)
    if mode == "refresh" and final_status == "complete":
        record_nightly_job_success(
            "refresh",
            target_date=target_date,
            result={
                "final_status": final_status,
                "measurement": results["measurement"],
                "scoring": results["scoring"],
                "triage": results["triage"],
            },
        )

    logger.info(
        "Daily pipeline for %s finished in %.1fs | status=%s | results=%s",
        target_date,
        total_elapsed,
        final_status,
        json.dumps(results),
    )
    try:
        deleted = _cleanup_old_checkpoints()
        if deleted:
            logger.info(
                "Checkpoint cleanup removed %d stale key(s) older than retention window",
                deleted,
            )
    except Exception:
        logger.exception("Checkpoint cleanup failed")
    return results


def store_discoveries(discoveries: list[DiscoveryResult]):
    if not discoveries:
        return

    for disc in discoveries:
        if disc.source == "google_trends":
            execute_write(
                """
                INSERT INTO google_trends_discovery
                    (query_category, topic_title, topic_type, growth_label,
                     interest_value, related_queries, discovery_date)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    disc.metadata.get("query_category", disc.category_context or ""),
                    disc.raw_title,
                    disc.metadata.get("topic_type"),
                    disc.growth_indicator,
                    disc.metadata.get("interest_value"),
                    disc.metadata.get("related_queries", []),
                    date.today(),
                ),
            )
        elif disc.source in ("kindle", "reddit", "instagram", "tiktok"):
            pass  # These sources store their own data during discover()
        else:
            logger.warning("Unknown discovery source: %s", disc.source)

    logger.info(
        "Stored %d discoveries from %s", len(discoveries), discoveries[0].source
    )


def store_metrics(metrics: list[MetricResult]):
    if not metrics:
        return

    for m in metrics:
        execute_write(
            """
            INSERT INTO signal_snapshot
                (topic_id, source, metric_name, metric_value, metadata, snapshot_date)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (topic_id, source, metric_name, snapshot_date)
            DO UPDATE SET
                metric_value = EXCLUDED.metric_value,
                metadata = EXCLUDED.metadata,
                captured_at = NOW()
            """,
            (
                m.topic_id,
                m.source,
                m.metric_name,
                m.metric_value,
                json.dumps(m.metadata),
                m.snapshot_date,
            ),
        )

    logger.info("Upserted %d metric snapshots", len(metrics))


def get_active_topics() -> list[dict]:
    rows = execute_query(
        """
        SELECT id, slug, display_name, aliases, category, subcategory, tags, status, source_config
        FROM topic
        WHERE status IN ('active', 'watching')
        ORDER BY id
        """
    )
    return [dict(row) for row in rows]


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Run the daily audience intelligence pipeline"
    )
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="Target date in YYYY-MM-DD format (defaults to today)",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--quick",
        action="store_true",
        help="Skip discovery, only measure topics with existing signals + score",
    )
    mode_group.add_argument(
        "--mode",
        choices=["full", "discovery", "refresh"],
        default=None,
        help="Run a targeted subset of the pipeline phases",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Ignore existing checkpoint for this date/mode and rerun all phases",
    )
    args = parser.parse_args()

    target = None
    if args.date:
        target = datetime.strptime(args.date, "%Y-%m-%d").date()

    run_daily_pipeline(
        target_date=target,
        quick=args.quick,
        force=args.force,
        mode=args.mode,
    )


if __name__ == "__main__":
    main()
