import json
from datetime import date

from scripts import audit_demo_data, remediate_demo_data


def test_build_audit_report_flags_expected_demo_data_issues(monkeypatch):
    def fake_query(sql, params=None):
        if "/* audit_ai_brief_conflicts */" in sql:
            return [
                {
                    "alert_id": 101,
                    "subject_title": "Contradictory Book",
                    "subject_author": "A. Author",
                    "missing_sources": ["reddit", "wikipedia"],
                }
            ]
        if "/* audit_dead_source_topics */" in sql:
            return [
                {
                    "topic_id": 202,
                    "display_name": "Dead Config Topic",
                    "dead_sources": ["goodreads", "google_trends"],
                }
            ]
        if "/* audit_stale_discovery_targets */" in sql:
            return [
                {
                    "alert_id": 303,
                    "source": "tiktok_book",
                    "subject_title": "Expired TikTok Hit",
                    "detected_date": date(2026, 3, 10),
                    "reason": "missing_current_review_target",
                }
            ]
        if "/* audit_missing_goodreads_history */" in sql:
            return [
                {
                    "topic_id": 404,
                    "display_name": "Thin Goodreads Topic",
                    "goodreads_book_id": "12345",
                    "history_months": 1,
                }
            ]
        raise AssertionError(sql)

    monkeypatch.setattr(audit_demo_data, "execute_query", fake_query)

    report = audit_demo_data.build_audit_report(today=date(2026, 4, 1))

    assert report == {
        "generated_at": "2026-04-01",
        "counts": {
            "ai_brief_conflicts": 1,
            "dead_source_topics": 1,
            "stale_discovery_targets": 1,
            "missing_goodreads_history": 1,
        },
        "ai_brief_conflicts": [
            {
                "alert_id": 101,
                "subject_title": "Contradictory Book",
                "subject_author": "A. Author",
                "missing_sources": ["reddit", "wikipedia"],
            }
        ],
        "dead_source_topics": [
            {
                "topic_id": 202,
                "display_name": "Dead Config Topic",
                "dead_sources": ["goodreads", "google_trends"],
            }
        ],
        "stale_discovery_targets": [
            {
                "alert_id": 303,
                "source": "tiktok_book",
                "subject_title": "Expired TikTok Hit",
                "detected_date": "2026-03-10",
                "reason": "missing_current_review_target",
            }
        ],
        "missing_goodreads_history": [
            {
                "topic_id": 404,
                "display_name": "Thin Goodreads Topic",
                "goodreads_book_id": "12345",
                "history_months": 1,
            }
        ],
    }


def test_print_report_emits_json(capsys):
    audit_demo_data.print_report(
        {
            "generated_at": "2026-04-01",
            "counts": {"ai_brief_conflicts": 1},
            "ai_brief_conflicts": [],
            "dead_source_topics": [],
            "stale_discovery_targets": [],
            "missing_goodreads_history": [],
        }
    )

    captured = capsys.readouterr()
    assert json.loads(captured.out)["generated_at"] == "2026-04-01"


def test_find_dead_source_topics_maps_keepa_to_kindle_snapshots(monkeypatch):
    monkeypatch.setattr(
        audit_demo_data,
        "execute_query",
        lambda sql, params=None: [
            {
                "topic_id": 11,
                "display_name": "Snapshot-backed Topic",
                "source_config": {
                    "keepa": {"asins": {"B000TEST": {}}},
                    "google_trends": {"query": "snapshot-backed topic"},
                },
                "snapshot_sources": {"kindle": 4},
            }
        ],
    )

    issues = audit_demo_data.find_dead_source_topics()

    assert issues == [
        {
            "topic_id": 11,
            "display_name": "Snapshot-backed Topic",
            "dead_sources": ["google_trends"],
        }
    ]


def test_apply_remediation_requires_explicit_flags(monkeypatch):
    called = []

    monkeypatch.setattr(
        remediate_demo_data,
        "dismiss_stale_discoveries",
        lambda items: called.append(("dismiss", items)),
    )
    monkeypatch.setattr(
        remediate_demo_data,
        "rerun_goodreads_backfills",
        lambda items: called.append(("goodreads", items)),
    )
    monkeypatch.setattr(
        remediate_demo_data,
        "clear_ai_brief_conflicts",
        lambda items: called.append(("ai_briefs", items)),
    )
    monkeypatch.setattr(
        remediate_demo_data,
        "prune_dead_topic_sources",
        lambda items: called.append(("prune", items)),
    )

    result = remediate_demo_data.apply_remediation(
        {
            "ai_brief_conflicts": [{"alert_id": 101}],
            "dead_source_topics": [{"topic_id": 202}],
            "stale_discovery_targets": [{"alert_id": 303}],
            "missing_goodreads_history": [{"topic_id": 404}],
        }
    )

    assert result == {
        "dismissed_discoveries": 0,
        "reran_goodreads_backfills": 0,
        "cleared_ai_briefs": 0,
        "pruned_topic_sources": 0,
    }
    assert called == []


def test_apply_remediation_runs_only_selected_actions(monkeypatch):
    called = []

    monkeypatch.setattr(
        remediate_demo_data,
        "dismiss_stale_discoveries",
        lambda items: called.append(("dismiss", items)) or len(items),
    )
    monkeypatch.setattr(
        remediate_demo_data,
        "rerun_goodreads_backfills",
        lambda items: called.append(("goodreads", items)) or len(items),
    )
    monkeypatch.setattr(
        remediate_demo_data,
        "clear_ai_brief_conflicts",
        lambda items: called.append(("ai_briefs", items)) or len(items),
    )
    monkeypatch.setattr(
        remediate_demo_data,
        "prune_dead_topic_sources",
        lambda items: called.append(("prune", items)) or len(items),
    )

    report = {
        "ai_brief_conflicts": [{"alert_id": 101}],
        "dead_source_topics": [{"topic_id": 202}],
        "stale_discovery_targets": [{"alert_id": 303}],
        "missing_goodreads_history": [{"topic_id": 404}],
    }

    result = remediate_demo_data.apply_remediation(
        report,
        dismiss_stale=True,
        clear_ai_briefs=True,
    )

    assert result == {
        "dismissed_discoveries": 1,
        "reran_goodreads_backfills": 0,
        "cleared_ai_briefs": 1,
        "pruned_topic_sources": 0,
    }
    assert called == [
        ("dismiss", [{"alert_id": 303}]),
        ("ai_briefs", [{"alert_id": 101}]),
    ]


def test_dismiss_stale_discoveries_batches_writes(monkeypatch):
    batch_calls = []

    monkeypatch.setattr(
        remediate_demo_data,
        "execute_batch",
        lambda sql, params_list: (
            batch_calls.append((sql, params_list)) or len(params_list)
        ),
    )

    count = remediate_demo_data.dismiss_stale_discoveries(
        [{"alert_id": 303}, {"alert_id": 304}, {"alert_id": None}]
    )

    assert count == 2
    assert len(batch_calls) == 1
    assert batch_calls[0][1] == [[303], [304]]


def test_clear_ai_brief_conflicts_batches_writes(monkeypatch):
    batch_calls = []

    monkeypatch.setattr(
        remediate_demo_data,
        "execute_batch",
        lambda sql, params_list: (
            batch_calls.append((sql, params_list)) or len(params_list)
        ),
    )

    count = remediate_demo_data.clear_ai_brief_conflicts(
        [{"alert_id": 101}, {"alert_id": 102}, {"alert_id": None}]
    )

    assert count == 2
    assert len(batch_calls) == 1
    assert batch_calls[0][1] == [[101], [102]]
