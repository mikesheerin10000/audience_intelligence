import json
import logging
from pathlib import Path

import yaml

from db.connection import execute_write

logger = logging.getLogger(__name__)

YAML_PATH = Path(__file__).resolve().parents[1] / "config" / "topics.yaml"

UPDATE_SQL = """
    UPDATE topic SET source_config = %s::jsonb, updated_at = NOW()
    WHERE id = %s
"""


def load_configs():
    with open(YAML_PATH, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    configs = {}
    for _slug, entry in data.items():
        topic_id = entry["topic_id"]
        configs[topic_id] = entry.get("sources", {})
    return configs


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    configs = load_configs()

    for topic_id, config in configs.items():
        config_json = json.dumps(config)
        execute_write(UPDATE_SQL, (config_json, topic_id))
        sources = list(config.keys())
        logger.info(
            "Topic %d: wrote %d sources (%s)",
            topic_id,
            len(sources),
            ", ".join(sources),
        )

    print(f"\nDone. Backfilled source_config for {len(configs)} topics.")


if __name__ == "__main__":
    main()
