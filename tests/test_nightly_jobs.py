from datetime import date

from jobs import nightly_kindle, nightly_tiktok


def test_nightly_kindle_runs_detection_after_partial_scan_with_rows(monkeypatch):
    calls = []
    categories = [{"id": 1, "amazon_node_id": "123", "category_name": "Romance"}]

    monkeypatch.setattr(nightly_kindle, "get_tracked_categories", lambda: categories)
    monkeypatch.setattr(
        nightly_kindle,
        "run_shared_kindle_scan",
        lambda *args, **kwargs: (
            calls.append(("scan", args, kwargs))
            or {"status": "partial", "rows_written": 12, "categories_remaining": 3}
        ),
    )
    monkeypatch.setattr(
        nightly_kindle,
        "run_kindle_detection",
        lambda *args, **kwargs: (
            calls.append(("detect", args, kwargs)) or [object()] * 5
        ),
    )
    monkeypatch.setattr(
        nightly_kindle, "mark_keepa_success_if_present", lambda *a, **k: None
    )
    monkeypatch.setattr(
        nightly_kindle,
        "record_nightly_job_success",
        lambda *args, **kwargs: calls.append(("record_success", args, kwargs)),
    )

    result = nightly_kindle.run(top_n=100, scan_date=date(2026, 4, 27))

    assert [call[0] for call in calls] == ["scan", "detect", "record_success"]
    assert calls[0][1][0] == categories
    assert calls[0][2]["today_only"] is True
    assert calls[0][2]["strict_today_only"] is True
    assert calls[1][2]["as_of_date"] == date(2026, 4, 27)
    assert calls[1][2]["corroborate"] is False
    assert calls[2][1] == ("kindle",)
    assert calls[2][2]["target_date"] == date(2026, 4, 27)
    assert calls[2][2]["result"]["alerts_detected"] == 5
    assert result == {
        "scan_status": "partial",
        "rows_written": 12,
        "categories_remaining": 3,
        "alerts_detected": 5,
    }


def test_nightly_kindle_skips_detection_when_scan_writes_no_rows(monkeypatch):
    calls = []

    monkeypatch.setattr(nightly_kindle, "get_tracked_categories", lambda: [{"id": 1}])
    monkeypatch.setattr(
        nightly_kindle,
        "run_shared_kindle_scan",
        lambda *args, **kwargs: {"status": "partial", "rows_written": 0},
    )
    monkeypatch.setattr(
        nightly_kindle,
        "run_kindle_detection",
        lambda *args, **kwargs: calls.append("detect"),
    )
    monkeypatch.setattr(
        nightly_kindle,
        "record_nightly_job_success",
        lambda *args, **kwargs: calls.append("record_success"),
    )

    result = nightly_kindle.run(top_n=100, scan_date=date(2026, 4, 27))

    assert calls == []
    assert result["alerts_detected"] == 0


def test_nightly_tiktok_runs_scan_then_detection(monkeypatch):
    calls = []
    groups = [{"id": 7, "name": "BookTok", "hashtags": ["booktok"], "topic_id": None}]

    monkeypatch.setattr(nightly_tiktok, "get_tracked_groups_full", lambda: groups)
    monkeypatch.setattr(
        nightly_tiktok,
        "scan_group",
        lambda group: calls.append(("scan_group", group["id"])) or 8,
    )
    monkeypatch.setattr(
        nightly_tiktok,
        "scan_keywords",
        lambda group: calls.append(("scan_keywords", group["id"])),
    )
    monkeypatch.setattr(
        nightly_tiktok,
        "run_group_detection",
        lambda as_of_date=None: (
            calls.append(("group_detection", as_of_date)) or [object(), object()]
        ),
    )
    monkeypatch.setattr(
        nightly_tiktok,
        "detect_spiking_books",
        lambda as_of_date=None, store_alerts=False: (
            calls.append(("book_detection", as_of_date, store_alerts)) or [object()]
        ),
    )
    monkeypatch.setattr(nightly_tiktok.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(
        nightly_tiktok,
        "record_nightly_job_success",
        lambda *args, **kwargs: calls.append(("record_success", args, kwargs)),
    )

    result = nightly_tiktok.run(scan_date=date(2026, 4, 27))

    assert calls == [
        ("scan_group", 7),
        ("scan_keywords", 7),
        ("group_detection", date(2026, 4, 27)),
        ("book_detection", date(2026, 4, 27), True),
        (
            "record_success",
            ("tiktok",),
            {
                "target_date": date(2026, 4, 27),
                "result": {
                    "groups_scanned": 1,
                    "rows_written": 8,
                    "group_alerts_detected": 2,
                    "book_alerts_detected": 1,
                },
            },
        ),
    ]
    assert result == {
        "groups_scanned": 1,
        "rows_written": 8,
        "group_alerts_detected": 2,
        "book_alerts_detected": 1,
    }
