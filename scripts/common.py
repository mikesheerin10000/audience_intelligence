import argparse
import json
import logging

UPSERT_SQL = """
    INSERT INTO signal_snapshot
        (topic_id, source, metric_name, metric_value, metadata, snapshot_date)
    VALUES (%s, %s, %s, %s, %s::jsonb, %s)
    ON CONFLICT (topic_id, source, metric_name, snapshot_date)
    DO UPDATE SET
        metric_value = EXCLUDED.metric_value,
        metadata     = EXCLUDED.metadata,
        captured_at  = NOW()
"""

UPSERT_SQL_NO_UPDATE = """
    INSERT INTO signal_snapshot
        (topic_id, source, metric_name, metric_value, metadata, snapshot_date)
    VALUES (%s, %s, %s, %s, %s::jsonb, %s)
    ON CONFLICT (topic_id, source, metric_name, snapshot_date)
    DO NOTHING
"""


def build_backfill_argparser(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--topic-id", type=int, help="Single topic ID")
    parser.add_argument("--all", action="store_true", help="All configured topics")
    parser.add_argument(
        "--config-json", type=str, help="JSON config override (e.g. from source_config)"
    )
    return parser


def resolve_targets(args, default_topics):
    if args.config_json:
        cfg = json.loads(args.config_json)
        if "label" not in cfg:
            cfg["label"] = f"Topic {args.topic_id}"
        return {args.topic_id: cfg}
    if args.all:
        return default_topics
    return {args.topic_id: default_topics[args.topic_id]}


def run_backfill_main(
    default_topics, backfill_fn, description, pre_check=None, extra_args=None
):
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    parser = build_backfill_argparser(description)
    if extra_args:
        extra_args(parser)
    args = parser.parse_args()

    if not args.topic_id and not args.all:
        parser.error("Provide --topic-id or --all")

    if pre_check:
        pre_check(args)

    targets = resolve_targets(args, default_topics)
    total = 0

    for tid, cfg in targets.items():
        label = cfg.get("label", cfg.get("name", f"Topic {tid}"))
        print(f"\n--- {label} (topic {tid}) ---")
        count = backfill_fn(tid, cfg, args)
        print(f"  Stored {count} data points")
        total += count

    print(f"\nDone. Stored {total} total data points across {len(targets)} topics.")
