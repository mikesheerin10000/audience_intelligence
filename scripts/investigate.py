import argparse
import json
import logging
import subprocess
import sys
import time
from datetime import date

from db.connection import execute_query
from engine.cross_platform import compute_composite_score, save_scores

logger = logging.getLogger(__name__)


def get_topic(topic_id):
    rows = execute_query(
        "SELECT id, slug, display_name, aliases FROM topic WHERE id = %s",
        (topic_id,),
    )
    if not rows:
        return None
    return dict(rows[0])


def get_source_config(topic_id):
    rows = execute_query(
        "SELECT source_config FROM topic WHERE id = %s",
        (topic_id,),
    )
    if rows and rows[0]["source_config"]:
        return rows[0]["source_config"]
    return {}


def has_api_key(name):
    try:
        from config import settings

        val = getattr(settings, name, None)
        return bool(val)
    except Exception:
        return False


def run_script(label, cmd):
    logger.info("--- %s ---", label)
    start = time.time()
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        elapsed = time.time() - start
        if result.returncode == 0:
            lines = result.stdout.strip().split("\n") if result.stdout.strip() else []
            count_lines = [
                line
                for line in lines
                if "upsert" in line.lower()
                or "stored" in line.lower()
                or "wrote" in line.lower()
            ]
            summary = (
                count_lines[-1]
                if count_lines
                else f"completed ({len(lines)} output lines)"
            )
            logger.info("  OK (%.1fs): %s", elapsed, summary)
            return True
        stderr_last = (
            result.stderr.strip().split("\n")[-1]
            if result.stderr.strip()
            else "unknown error"
        )
        logger.warning("  FAILED (%.1fs): %s", elapsed, stderr_last)
        return False
    except subprocess.TimeoutExpired:
        logger.warning("  TIMEOUT after 300s")
        return False
    except Exception as e:
        logger.warning("  ERROR: %s", e)
        return False


def investigate(topic_id, skip_sources=None):
    skip = set(skip_sources or [])
    topic = get_topic(topic_id)
    if not topic:
        logger.error("Topic %d not found in database", topic_id)
        return

    config = get_source_config(topic_id)

    logger.info("Investigating topic %d: %s", topic_id, topic["display_name"])
    logger.info("Slug: %s | Aliases: %s", topic["slug"], topic.get("aliases"))
    if config:
        logger.info("Source config: %s", list(config.keys()))
    else:
        logger.info("No source_config found (run: just resolve %d)", topic_id)

    results = {}
    tid = str(topic_id)
    uv = [sys.executable, "-m"]

    # 1. Google Trends (pytrends, no API key needed -- uses slug/aliases, not source_config)
    if "google_trends" not in skip:
        keywords = [topic["slug"].replace("-", " ")]
        aliases = topic.get("aliases") or []
        if aliases:
            keywords.extend(aliases[:4])
        results["Google Trends"] = run_script(
            "Google Trends",
            [
                *uv,
                "scripts.backfill_google_trends",
                "--topic-id",
                tid,
                "--keywords",
                *keywords[:5],
            ],
        )

    # 2. Reddit (dedicated subs via daily pipeline, broader subs via mention search)
    if "reddit" not in skip:
        has_communities = execute_query(
            "SELECT 1 FROM reddit_community WHERE topic_id = %s AND tracked = TRUE LIMIT 1",
            (topic_id,),
        )
        if has_communities:
            results["Reddit"] = run_script(
                "Reddit (measure)",
                [*uv, "scripts.investigate", "--_measure-reddit", tid],
            )

        reddit_cfg = config.get("reddit", {})
        broader_subs = reddit_cfg.get("broader", [])
        reddit_keywords = reddit_cfg.get("keywords", [])
        if not reddit_keywords:
            reddit_keywords = [topic["slug"].replace("-", " ")]
            aliases = topic.get("aliases") or []
            if aliases:
                reddit_keywords.extend(aliases[:2])
        if broader_subs:
            cmd = [
                *uv,
                "scripts.backfill_reddit_mentions",
                "--topic-id",
                tid,
                "--keywords",
                *reddit_keywords,
                "--subreddits",
                *broader_subs,
            ]
            results["Reddit (broader)"] = run_script("Reddit (broader mentions)", cmd)
        elif not has_communities:
            logger.info("--- Reddit ---")
            logger.info(
                "  SKIPPED: no reddit_community rows and no broader subs configured for topic %d",
                topic_id,
            )
            results["Reddit"] = None

    # 3. Wikipedia
    if "wikipedia" not in skip:
        wiki_cfg = config.get("wikipedia")
        if wiki_cfg:
            results["Wikipedia"] = run_script(
                "Wikipedia",
                [
                    *uv,
                    "scripts.backfill_wikipedia",
                    "--topic-id",
                    tid,
                    "--config-json",
                    json.dumps(wiki_cfg),
                ],
            )
        else:
            logger.info("--- Wikipedia ---")
            logger.info(
                "  SKIPPED: no wikipedia config (run: just resolve %d)", topic_id
            )
            results["Wikipedia"] = None

    # 4. AO3
    if "ao3" not in skip:
        ao3_cfg = config.get("ao3")
        if ao3_cfg:
            results["AO3"] = run_script(
                "AO3",
                [
                    *uv,
                    "scripts.backfill_ao3",
                    "--topic-id",
                    tid,
                    "--config-json",
                    json.dumps(ao3_cfg),
                ],
            )
        else:
            logger.info("--- AO3 ---")
            logger.info("  SKIPPED: no ao3 config (run: just resolve %d)", topic_id)
            results["AO3"] = None

    # 5. Goodreads
    if "goodreads" not in skip:
        gr_cfg = config.get("goodreads")
        if gr_cfg:
            results["Goodreads"] = run_script(
                "Goodreads",
                [
                    *uv,
                    "scripts.backfill_goodreads",
                    "--topic-id",
                    tid,
                    "--config-json",
                    json.dumps(gr_cfg),
                ],
            )
        else:
            logger.info("--- Goodreads ---")
            logger.info(
                "  SKIPPED: no goodreads config (run: just resolve %d)", topic_id
            )
            results["Goodreads"] = None

    # 6. Tumblr
    if "tumblr" not in skip:
        if has_api_key("TUMBLR_API_KEY"):
            tumblr_cfg = config.get("tumblr")
            if tumblr_cfg:
                results["Tumblr"] = run_script(
                    "Tumblr",
                    [
                        *uv,
                        "scripts.backfill_tumblr",
                        "--topic-id",
                        tid,
                        "--config-json",
                        json.dumps(tumblr_cfg),
                    ],
                )
            else:
                logger.info("--- Tumblr ---")
                logger.info(
                    "  SKIPPED: no tumblr config (run: just resolve %d)", topic_id
                )
                results["Tumblr"] = None
        else:
            logger.info("--- Tumblr ---")
            logger.info("  SKIPPED: TUMBLR_API_KEY not set")
            results["Tumblr"] = None

    # 7. YouTube
    if "youtube" not in skip:
        if has_api_key("YOUTUBE_API_KEY"):
            yt_cfg = config.get("youtube")
            if yt_cfg:
                results["YouTube"] = run_script(
                    "YouTube",
                    [
                        *uv,
                        "scripts.backfill_youtube",
                        "--topic-id",
                        tid,
                        "--config-json",
                        json.dumps(yt_cfg),
                    ],
                )
            else:
                logger.info("--- YouTube ---")
                logger.info(
                    "  SKIPPED: no youtube config (run: just resolve %d)", topic_id
                )
                results["YouTube"] = None
        else:
            logger.info("--- YouTube ---")
            logger.info("  SKIPPED: YOUTUBE_API_KEY not set")
            results["YouTube"] = None

    # 8. Bluesky
    if "bluesky" not in skip:
        bluesky_cfg = config.get("bluesky")
        if bluesky_cfg:
            results["Bluesky"] = run_script(
                "Bluesky",
                [
                    *uv,
                    "scripts.backfill_bluesky",
                    "--topic-id",
                    tid,
                    "--config-json",
                    json.dumps(bluesky_cfg),
                ],
            )
        else:
            fallback_kw = [topic["slug"].replace("-", " ")]
            aliases = topic.get("aliases") or []
            if aliases:
                fallback_kw.extend(aliases[:2])
            fallback_cfg = {"keywords": fallback_kw, "label": topic["display_name"]}
            results["Bluesky"] = run_script(
                "Bluesky (fallback keywords)",
                [
                    *uv,
                    "scripts.backfill_bluesky",
                    "--topic-id",
                    tid,
                    "--config-json",
                    json.dumps(fallback_cfg),
                ],
            )

    # 9. Open Library
    if "openlibrary" not in skip:
        ol_cfg = config.get("openlibrary")
        if ol_cfg:
            results["Open Library"] = run_script(
                "Open Library",
                [
                    *uv,
                    "scripts.backfill_openlibrary",
                    "--topic-id",
                    tid,
                    "--config-json",
                    json.dumps(ol_cfg),
                ],
            )
        else:
            logger.info("--- Open Library ---")
            logger.info(
                "  SKIPPED: no openlibrary config (run: just resolve %d)", topic_id
            )
            results["Open Library"] = None

    # 10. Keepa (Kindle BSR)
    if "keepa" not in skip:
        if has_api_key("KEEPA_API_KEY"):
            keepa_cfg = config.get("keepa")
            if keepa_cfg:
                results["Keepa"] = run_script(
                    "Keepa (Kindle BSR)",
                    [
                        *uv,
                        "scripts.backfill_keepa",
                        "--topic-id",
                        tid,
                        "--config-json",
                        json.dumps(keepa_cfg),
                    ],
                )
            else:
                logger.info("--- Keepa ---")
                logger.info(
                    "  SKIPPED: no keepa config (run: just resolve %d)", topic_id
                )
                results["Keepa"] = None
        else:
            logger.info("--- Keepa ---")
            logger.info("  SKIPPED: KEEPA_API_KEY not set")
            results["Keepa"] = None

    # 11. TikTok
    if "tiktok" not in skip:
        if has_api_key("ENSEMBLEDATA_API_TOKEN"):
            tiktok_cfg = config.get("tiktok")
            if tiktok_cfg:
                results["TikTok"] = run_script(
                    "TikTok",
                    [
                        *uv,
                        "scripts.backfill_tiktok_keywords",
                        "--topic-id",
                        tid,
                        "--config-json",
                        json.dumps(tiktok_cfg),
                    ],
                )
            else:
                fallback_cfg = {
                    "keywords": [topic["display_name"]],
                    "label": topic["display_name"],
                }
                results["TikTok"] = run_script(
                    "TikTok (fallback keywords)",
                    [
                        *uv,
                        "scripts.backfill_tiktok_keywords",
                        "--topic-id",
                        tid,
                        "--config-json",
                        json.dumps(fallback_cfg),
                    ],
                )
        else:
            logger.info("--- TikTok ---")
            logger.info("  SKIPPED: ENSEMBLEDATA_API_TOKEN not set")
            results["TikTok"] = None

    # 9. Re-score
    logger.info("--- Scoring ---")
    try:
        score = compute_composite_score(topic_id, date.today())
        save_scores([score], date.today())
        logger.info(
            "  Composite score: %.1f (platforms: %d)",
            score["composite_score"],
            score["platform_count"],
        )
        results["Scoring"] = True
    except Exception as e:
        logger.warning("  Scoring failed: %s", e)
        results["Scoring"] = False

    # Summary
    logger.info("")
    logger.info("=== Summary for %s (topic %d) ===", topic["display_name"], topic_id)
    for source, status in results.items():
        if status is True:
            logger.info("  %-15s OK", source)
        elif status is False:
            logger.info("  %-15s FAILED", source)
        else:
            logger.info("  %-15s SKIPPED", source)


def _measure_reddit(topic_id):
    from jobs.daily_discovery import store_metrics
    from sources.reddit import RedditSource

    source = RedditSource()
    topic = get_topic(topic_id)
    if not topic:
        return
    metrics = source.measure(topic_id, topic["slug"], topic.get("aliases") or [])
    if metrics:
        store_metrics(metrics)
        logger.info("Stored %d Reddit metrics", len(metrics))


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Investigate a topic across all data sources"
    )
    parser.add_argument("topic_id", type=int, nargs="?", help="Topic ID to investigate")
    parser.add_argument(
        "--skip",
        nargs="*",
        default=[],
        help="Sources to skip (google_trends, reddit, wikipedia, "
        "ao3, goodreads, tumblr, youtube, keepa, tiktok)",
    )
    parser.add_argument(
        "--_measure-reddit", type=int, metavar="TOPIC_ID", help=argparse.SUPPRESS
    )
    args = parser.parse_args()

    if args._measure_reddit:
        _measure_reddit(args._measure_reddit)
        return

    if not args.topic_id:
        parser.error("topic_id is required")

    investigate(args.topic_id, skip_sources=args.skip)


if __name__ == "__main__":
    main()
