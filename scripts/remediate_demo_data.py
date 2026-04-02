from __future__ import annotations

import argparse
import json

from db.connection import execute_batch, execute_query, execute_write
from scripts import audit_demo_data, backfill_goodreads


def dismiss_stale_discoveries(items: list[dict[str, object]]) -> int:
    params_list = [
        [alert_id]
        for item in items
        if (alert_id := item.get("alert_id")) is not None
    ]
    if not params_list:
        return 0
    return execute_batch(
        """
        UPDATE discovery_alert
        SET status = 'dismissed',
            updated_at = NOW()
        WHERE id = %s
          AND status = 'new'
        """,
        params_list,
    )


def rerun_goodreads_backfills(items: list[dict[str, object]]) -> int:
    # Goodreads backfills fan out into their own ingest flow, so this step remains
    # intentionally best-effort and item-wise rather than a single DB transaction.
    count = 0
    for item in items:
        topic_id = item.get("topic_id")
        book_id = item.get("goodreads_book_id")
        if topic_id is None or not book_id:
            continue
        backfill_goodreads.backfill_topic(
            int(topic_id),
            {
                "book_id": str(book_id),
                "title": str(item.get("display_name") or f"Topic {topic_id}"),
                "label": str(item.get("display_name") or f"Topic {topic_id}"),
            },
            None,
        )
        count += 1
    return count


def clear_ai_brief_conflicts(items: list[dict[str, object]]) -> int:
    params_list = [
        [alert_id]
        for item in items
        if (alert_id := item.get("alert_id")) is not None
    ]
    if not params_list:
        return 0
    return execute_batch(
        """
        UPDATE discovery_alert
        SET corroboration = COALESCE(corroboration, '{}'::jsonb) - 'ai_digest',
            updated_at = NOW()
        WHERE id = %s
        """,
        params_list,
    )


def prune_dead_topic_sources(items: list[dict[str, object]]) -> int:
    count = 0
    for item in items:
        topic_id = item.get("topic_id")
        dead_sources = item.get("dead_sources")
        if topic_id is None or not dead_sources:
            continue
        rows = execute_query(
            "SELECT source_config FROM topic WHERE id = %s",
            [topic_id],
        )
        if not rows:
            continue
        source_config = rows[0].get("source_config")
        if isinstance(source_config, str):
            source_config = json.loads(source_config)
        if not isinstance(source_config, dict):
            continue
        next_config = dict(source_config)
        changed = False
        for source in dead_sources:
            if source in next_config:
                del next_config[source]
                changed = True
        if not changed:
            continue
        execute_write(
            """
            UPDATE topic
            SET source_config = %s::jsonb,
                updated_at = NOW()
            WHERE id = %s
            """,
            [json.dumps(next_config), topic_id],
        )
        count += 1
    return count


def apply_remediation(
    report: dict[str, object],
    *,
    dismiss_stale: bool = False,
    rerun_goodreads: bool = False,
    clear_ai_briefs: bool = False,
    prune_dead_sources: bool = False,
) -> dict[str, int]:
    results = {
        "dismissed_discoveries": 0,
        "reran_goodreads_backfills": 0,
        "cleared_ai_briefs": 0,
        "pruned_topic_sources": 0,
    }

    if dismiss_stale:
        results["dismissed_discoveries"] = dismiss_stale_discoveries(
            list(report.get("stale_discovery_targets") or [])
        )
    if rerun_goodreads:
        results["reran_goodreads_backfills"] = rerun_goodreads_backfills(
            list(report.get("missing_goodreads_history") or [])
        )
    if clear_ai_briefs:
        results["cleared_ai_briefs"] = clear_ai_brief_conflicts(
            list(report.get("ai_brief_conflicts") or [])
        )
    if prune_dead_sources:
        results["pruned_topic_sources"] = prune_dead_topic_sources(
            list(report.get("dead_source_topics") or [])
        )

    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Apply explicit demo-data remediation actions.",
    )
    parser.add_argument(
        "--dismiss-stale-discoveries",
        action="store_true",
        help="Dismiss stale discovery alerts that no longer have a usable review target.",
    )
    parser.add_argument(
        "--rerun-goodreads-backfills",
        action="store_true",
        help="Re-run Goodreads backfills for tracked topics missing monthly history.",
    )
    parser.add_argument(
        "--clear-ai-brief-conflicts",
        action="store_true",
        help="Remove contradictory AI Brief payloads from promoted alerts.",
    )
    parser.add_argument(
        "--prune-dead-sources",
        action="store_true",
        help="Remove dead source_config entries from affected topics.",
    )
    args = parser.parse_args(argv)

    report = audit_demo_data.build_audit_report()
    results = apply_remediation(
        report,
        dismiss_stale=args.dismiss_stale_discoveries,
        rerun_goodreads=args.rerun_goodreads_backfills,
        clear_ai_briefs=args.clear_ai_brief_conflicts,
        prune_dead_sources=args.prune_dead_sources,
    )
    print(json.dumps(results, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
