from scripts import remediate_duplicate_alerts


def test_find_duplicate_alerts_targets_tiktok_books_and_kindle_asins(monkeypatch):
    captured = {}

    def fake_query(sql, params=None):
        captured["sql"] = " ".join(sql.split())
        captured["params"] = params
        return [
            {
                "id": 10,
                "keeper_id": 11,
                "source": "tiktok_book",
                "subject_title": "Duplicate Book",
            }
        ]

    monkeypatch.setattr(remediate_duplicate_alerts, "execute_query", fake_query)

    rows = remediate_duplicate_alerts.find_duplicate_alerts(limit=25)

    assert rows == [
        {
            "id": 10,
            "keeper_id": 11,
            "source": "tiktok_book",
            "subject_title": "Duplicate Book",
        }
    ]
    assert "older.source = 'tiktok_book'" in captured["sql"]
    assert "older.source = 'kindle'" in captured["sql"]
    assert (
        "newer.detected_date <= older.detected_date + INTERVAL '7 days'"
        in captured["sql"]
    )
    assert captured["params"] == [25]


def test_dry_run_duplicate_alert_remediation_is_read_only(monkeypatch):
    calls = []

    monkeypatch.setattr(
        remediate_duplicate_alerts,
        "find_duplicate_alerts",
        lambda limit=None: calls.append(("find", limit)) or [{"id": 10}],
    )
    monkeypatch.setattr(
        remediate_duplicate_alerts,
        "archive_duplicate_alerts",
        lambda: calls.append(("archive", None)),
    )

    result = remediate_duplicate_alerts.remediate_duplicate_alerts(
        apply=False,
        limit=10,
    )

    assert result == {"mode": "dry-run", "candidate_count": 1, "archived_count": 0}
    assert calls == [("find", 10)]


def test_apply_duplicate_alert_remediation_archives_candidates(monkeypatch):
    calls = []

    monkeypatch.setattr(
        remediate_duplicate_alerts,
        "find_duplicate_alerts",
        lambda limit=None: calls.append(("find", limit)) or [{"id": 10}, {"id": 12}],
    )
    monkeypatch.setattr(
        remediate_duplicate_alerts,
        "archive_duplicate_alerts",
        lambda: calls.append(("archive", None)) or [{"id": 10}, {"id": 12}],
    )

    result = remediate_duplicate_alerts.remediate_duplicate_alerts(
        apply=True,
        limit=10,
    )

    assert result == {"mode": "apply", "candidate_count": 2, "archived_count": 2}
    assert calls == [("find", 10), ("archive", None)]


def test_archive_duplicate_alerts_marks_rows_archived(monkeypatch):
    captured = {}

    def fake_write(sql, params=None):
        captured["sql"] = " ".join(sql.split())
        captured["params"] = params
        return [{"id": 10, "status": "archived"}]

    monkeypatch.setattr(remediate_duplicate_alerts, "execute_write", fake_write)

    rows = remediate_duplicate_alerts.archive_duplicate_alerts()

    assert rows == [{"id": 10, "status": "archived"}]
    assert "UPDATE discovery_alert da SET status = 'archived'" in captured["sql"]
    assert "archived_duplicate" in captured["sql"]
    assert "DELETE" not in captured["sql"]
    assert captured["params"] is None
