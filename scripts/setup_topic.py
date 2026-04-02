import argparse
import logging

from scripts import investigate as investigate_mod
from scripts import resolve_sources

logger = logging.getLogger(__name__)


def _usable_source_config(topic_id, resolved_config):
    if isinstance(resolved_config, dict) and resolved_config:
        return resolved_config

    existing = investigate_mod.get_source_config(topic_id)
    if isinstance(existing, dict):
        return existing
    return {}


def setup_topic(topic_id, skip_validation=False, skip_sources=None):
    try:
        resolved_config = resolve_sources.resolve(
            topic_id, skip_validation=skip_validation
        )
    except Exception:
        logger.exception("Topic %d setup failed during resolve", topic_id)
        return {
            "resolved": False,
            "investigated": False,
            "reason": "resolve_failed",
            "source_config_keys": [],
        }
    source_config = _usable_source_config(topic_id, resolved_config)

    if not source_config:
        logger.warning(
            "Topic %d setup found no usable source_config after resolution; skipping investigate",
            topic_id,
        )
        return {
            "resolved": False,
            "investigated": False,
            "reason": "missing_source_config",
            "source_config_keys": [],
        }

    if resolved_config is None:
        logger.info(
            "Topic %d setup reusing existing source_config after resolve returned no new sources",
            topic_id,
        )

    try:
        investigate_results = investigate_mod.investigate(
            topic_id, skip_sources=skip_sources
        )
    except Exception:
        logger.exception("Topic %d setup failed during investigate", topic_id)
        return {
            "resolved": resolved_config is not None,
            "investigated": False,
            "reason": "investigate_failed",
            "source_config_keys": sorted(source_config.keys()),
        }
    return {
        "resolved": resolved_config is not None,
        "investigated": True,
        "source_config_keys": sorted(source_config.keys()),
        "results": investigate_results,
    }


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Resolve sources and investigate a topic in a single sequential flow"
    )
    parser.add_argument("topic_id", type=int, help="Topic ID to set up")
    parser.add_argument(
        "--skip-validation",
        action="store_true",
        help="Skip validation during source resolution",
    )
    parser.add_argument(
        "--skip",
        nargs="*",
        default=[],
        help="Sources to skip during investigation",
    )
    args = parser.parse_args()

    result = setup_topic(
        args.topic_id,
        skip_validation=args.skip_validation,
        skip_sources=args.skip,
    )
    if not result["investigated"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
