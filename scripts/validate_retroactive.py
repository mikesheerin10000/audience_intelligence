import logging

from engine.topic_resolver import generate_slug
from sources.google_trends import GoogleTrendsSource
from sources.youtube import YouTubeSource

logger = logging.getLogger(__name__)

VALIDATION_CASES = [
    {
        "name": "Heated Rivalry",
        "search_terms": [
            "heated rivalry book",
            "heated rivalry rachel reid",
            "gay hockey romance",
        ],
        "category": "books",
        "expected_signals": ["kindle", "google_trends", "reddit"],
    },
    {
        "name": "The Bear",
        "search_terms": [
            "the bear tv show",
            "kitchen culture",
            "fine dining show",
            "restaurant drama",
        ],
        "category": "food",
        "expected_signals": ["google_trends", "youtube", "reddit"],
    },
    {
        "name": "Cozy Mystery",
        "search_terms": ["cozy mystery", "cozy mystery books", "cozy murder mystery"],
        "category": "books",
        "expected_signals": ["kindle", "google_trends", "youtube", "tiktok"],
    },
    {
        "name": "Cottagecore",
        "search_terms": ["cottagecore", "cottage renovation", "homesteading"],
        "category": "lifestyle",
        "expected_signals": ["google_trends", "youtube", "reddit", "tiktok"],
    },
    {
        "name": "Wednesday Addams",
        "search_terms": ["wednesday addams", "addams family", "wednesday netflix"],
        "category": "entertainment",
        "expected_signals": ["google_trends", "youtube", "reddit"],
    },
]


def validate_case(case):
    logger.info("Validating: %s", case["name"])
    results = {"name": case["name"], "signals_found": {}}

    gt = GoogleTrendsSource()
    for term in case["search_terms"][:2]:
        try:
            metrics = gt.measure(
                topic_id=0,
                topic_slug=generate_slug(term),
                aliases=case["search_terms"],
            )
            if metrics:
                max_val = max(m.metric_value for m in metrics)
                results["signals_found"]["google_trends"] = {
                    "max_value": max_val,
                    "metrics_count": len(metrics),
                }
                logger.info(
                    "  Google Trends: max_value=%.1f (%d metrics)",
                    max_val,
                    len(metrics),
                )
            break
        except Exception as e:
            logger.warning("  Google Trends failed for '%s': %s", term, e)

    yt = YouTubeSource()
    try:
        metrics = yt.measure(
            topic_id=0,
            topic_slug=generate_slug(case["search_terms"][0]),
            aliases=case["search_terms"][1:],
        )
        if metrics:
            video_count = next(
                (m.metric_value for m in metrics if m.metric_name == "video_count_7d"),
                0,
            )
            total_views = next(
                (m.metric_value for m in metrics if m.metric_name == "total_views_7d"),
                0,
            )
            results["signals_found"]["youtube"] = {
                "video_count_7d": video_count,
                "total_views_7d": total_views,
            }
            logger.info("  YouTube: %d videos, %d views", video_count, total_views)
    except Exception as e:
        logger.warning("  YouTube failed: %s", e)

    expected = set(case["expected_signals"])
    found = set(results["signals_found"].keys())
    overlap = expected & found
    logger.info(
        "  Result: found %d/%d expected signals (%s)",
        len(overlap),
        len(expected),
        ", ".join(sorted(overlap)) or "none",
    )

    return results


def run_validation():
    logger.info("Starting retroactive validation with %d cases", len(VALIDATION_CASES))
    all_results = []
    for case in VALIDATION_CASES:
        result = validate_case(case)
        all_results.append(result)

    logger.info("Validation complete:")
    for r in all_results:
        signals = ", ".join(r["signals_found"].keys()) or "none"
        logger.info("  %s: %s", r["name"], signals)

    return all_results


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    run_validation()
