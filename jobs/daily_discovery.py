import argparse
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime

from config import settings
from db.connection import execute_query, execute_write
from engine import cross_platform, topic_resolver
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

# TODO: re-enable YouTube once scoring weights are uncommented in
# config/scoring_weights.py and engine/spike_detector.py
# from sources.youtube import YouTubeSource

logger = logging.getLogger(__name__)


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


def run_daily_pipeline(target_date=None, quick=False):
    target_date = target_date or date.today()
    pipeline_start = time.time()
    logger.info(
        "Starting %s pipeline for %s", "quick" if quick else "full", target_date
    )

    results = {
        "target_date": str(target_date),
        "mode": "quick" if quick else "full",
        "google_trends": {"status": "skipped"},
        "kindle": {"status": "skipped"},
        "reddit": {"status": "skipped"},
        "tiktok": {"status": "skipped"},
        "instagram": {"status": "skipped"},
        "topic_resolution": {"status": "skipped"},
        "measurement": {"status": "skipped"},
        "scoring": {"status": "skipped"},
    }

    if not quick:
        # Step 1: Kindle bestseller discovery (primary)
        try:
            step_start = time.time()
            logger.info("Step 1: Kindle discovery")
            kindle_source = KindleSource()
            kindle_discoveries = kindle_source.discover()
            store_discoveries(kindle_discoveries)
            elapsed = time.time() - step_start
            results["kindle"] = {
                "status": "ok",
                "count": len(kindle_discoveries),
                "elapsed_sec": round(elapsed, 2),
            }
            logger.info(
                "Step 1 complete: %d discoveries in %.1fs",
                len(kindle_discoveries),
                elapsed,
            )
        except Exception:
            logger.exception("Step 1 failed: Kindle discovery")
            results["kindle"] = {"status": "error"}

        # Step 2: Google Trends discovery (supplementary)
        try:
            step_start = time.time()
            logger.info("Step 2: Google Trends discovery")
            gt_source = GoogleTrendsSource()
            gt_discoveries = gt_source.discover()
            store_discoveries(gt_discoveries)
            elapsed = time.time() - step_start
            results["google_trends"] = {
                "status": "ok",
                "count": len(gt_discoveries),
                "elapsed_sec": round(elapsed, 2),
            }
            logger.info(
                "Step 2 complete: %d discoveries in %.1fs",
                len(gt_discoveries),
                elapsed,
            )
        except Exception:
            logger.exception("Step 2 failed: Google Trends discovery")
            results["google_trends"] = {"status": "error"}

        # Step 3: Reddit community discovery (supplementary)
        try:
            step_start = time.time()
            logger.info("Step 3: Reddit discovery")
            reddit_source = RedditSource()
            reddit_discoveries = reddit_source.discover()
            store_discoveries(reddit_discoveries)
            elapsed = time.time() - step_start
            results["reddit"] = {
                "status": "ok",
                "count": len(reddit_discoveries),
                "elapsed_sec": round(elapsed, 2),
            }
            logger.info(
                "Step 3 complete: %d discoveries in %.1fs",
                len(reddit_discoveries),
                elapsed,
            )
        except Exception:
            logger.exception("Step 3 failed: Reddit discovery")
            results["reddit"] = {"status": "error"}

        # Step 3b: TikTok hashtag discovery
        try:
            step_start = time.time()
            logger.info("Step 3b: TikTok discovery")
            tiktok_source = TikTokSource()
            tiktok_discoveries = tiktok_source.discover()
            store_discoveries(tiktok_discoveries)
            elapsed = time.time() - step_start
            results["tiktok"] = {
                "status": "ok",
                "count": len(tiktok_discoveries),
                "elapsed_sec": round(elapsed, 2),
            }
            logger.info(
                "Step 3b complete: %d discoveries in %.1fs",
                len(tiktok_discoveries),
                elapsed,
            )
        except Exception:
            logger.exception("Step 3b failed: TikTok discovery")
            results["tiktok"] = {"status": "error"}

        # Step 3c: Instagram hashtag discovery
        if settings.INSTAGRAM_DISCOVERY_ENABLED:
            try:
                step_start = time.time()
                logger.info("Step 3c: Instagram discovery")
                ig_source = InstagramSource()
                ig_discoveries = ig_source.discover()
                store_discoveries(ig_discoveries)
                elapsed = time.time() - step_start
                results["instagram"] = {
                    "status": "ok",
                    "count": len(ig_discoveries),
                    "elapsed_sec": round(elapsed, 2),
                }
                logger.info(
                    "Step 3c complete: %d discoveries in %.1fs",
                    len(ig_discoveries),
                    elapsed,
                )
            except Exception:
                logger.exception("Step 3c failed: Instagram discovery")
                results["instagram"] = {"status": "error"}
        else:
            logger.info(
                "Step 3c: Instagram discovery disabled (INSTAGRAM_DISCOVERY_ENABLED=false)"
            )

        # Step 4: Topic resolution
        try:
            step_start = time.time()
            logger.info("Step 4: Topic resolution")
            resolved = topic_resolver.resolve_all_pending()
            elapsed = time.time() - step_start
            results["topic_resolution"] = {
                "status": "ok",
                "resolved": resolved
                if isinstance(resolved, int)
                else len(resolved)
                if resolved
                else 0,
                "elapsed_sec": round(elapsed, 2),
            }
            logger.info("Step 4 complete in %.1fs", elapsed)
        except Exception:
            logger.exception("Step 4 failed: Topic resolution")
            results["topic_resolution"] = {"status": "error"}

    # Step 5: Measurement pass
    try:
        step_start = time.time()
        logger.info("Step 5: Measurement pass")
        if quick:
            active_topics = get_topics_with_signals()
            logger.info(
                "Quick mode: measuring %d topics with existing signals",
                len(active_topics),
            )
        else:
            active_topics = get_active_topics()
        # Sources grouped by concurrency safety:
        # - rate_limited: share API quotas, run one-topic-at-a-time
        # - fast: DB-only or generous APIs, safe to parallelize across topics
        rate_limited_sources = [
            GoogleTrendsSource(),
            RedditSource(),
            AO3Source(),
            GoodreadsSource(),
            KeepaBsrSource(),
            ThreadsSource(),
        ]
        fast_sources = [
            KindleSource(),
            # TODO: re-enable YouTubeSource() once scoring weights are active
            WikipediaSource(),
            BlueskySource(),
            TumblrSource(),
            OpenLibrarySource(),
            TikTokSource(),
            InstagramSource(),
            ArcticShiftSource(),
            TMDBSource(),
            GoogleBooksSource(),
        ]
        total_metrics = 0

        def measure_topic(topic, sources_list):
            topic_id = topic["id"]
            topic_slug = topic["slug"]
            aliases = topic.get("aliases") or []
            count = 0
            for source in sources_list:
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
            total_metrics += measure_topic(topic, rate_limited_sources)

        # Run fast sources in parallel across topics (max 4 threads)
        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = {
                executor.submit(measure_topic, topic, fast_sources): topic
                for topic in active_topics
            }
            for future in as_completed(futures):
                topic = futures[future]
                try:
                    total_metrics += future.result()
                except Exception:
                    logger.exception(
                        "Parallel measurement failed for topic %s",
                        topic.get("slug", "?"),
                    )

        elapsed = time.time() - step_start
        results["measurement"] = {
            "status": "ok",
            "topics_measured": len(active_topics),
            "metrics_stored": total_metrics,
            "elapsed_sec": round(elapsed, 2),
        }
        logger.info(
            "Step 5 complete: %d metrics for %d topics in %.1fs",
            total_metrics,
            len(active_topics),
            elapsed,
        )
    except Exception:
        logger.exception("Step 5 failed: Measurement pass")
        results["measurement"] = {"status": "error"}

    # Step 6: Scoring
    try:
        step_start = time.time()
        logger.info("Step 6: Daily scoring")
        cross_platform.run_daily_scoring(target_date)
        elapsed = time.time() - step_start
        results["scoring"] = {
            "status": "ok",
            "elapsed_sec": round(elapsed, 2),
        }
        logger.info("Step 6 complete in %.1fs", elapsed)
    except Exception:
        logger.exception("Step 6 failed: Scoring")
        results["scoring"] = {"status": "error"}

    # Log pipeline results
    total_elapsed = time.time() - pipeline_start
    results["total_elapsed_sec"] = round(total_elapsed, 2)
    logger.info(
        "Daily pipeline for %s finished in %.1fs | results=%s",
        target_date,
        total_elapsed,
        json.dumps(results),
    )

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
        elif disc.source == "youtube":
            execute_write(
                """
                INSERT INTO youtube_discovery
                    (search_query, video_id, channel_id, channel_title,
                     video_title, publish_date, view_count, like_count,
                     comment_count, category_id, description, tags, discovery_date)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    disc.metadata.get("search_query", ""),
                    disc.metadata.get("video_id", ""),
                    disc.metadata.get("channel_id"),
                    disc.metadata.get("channel_title"),
                    disc.raw_title,
                    disc.metadata.get("publish_date"),
                    disc.metadata.get("view_count"),
                    disc.metadata.get("like_count"),
                    disc.metadata.get("comment_count"),
                    disc.metadata.get("category_id"),
                    disc.metadata.get("description"),
                    disc.metadata.get("tags", []),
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
    parser.add_argument(
        "--quick",
        action="store_true",
        help="Skip discovery, only measure topics with existing signals + score",
    )
    args = parser.parse_args()

    target = None
    if args.date:
        target = datetime.strptime(args.date, "%Y-%m-%d").date()

    run_daily_pipeline(target_date=target, quick=args.quick)


if __name__ == "__main__":
    main()
