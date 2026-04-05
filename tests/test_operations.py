from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import api.app as app_mod
from api.app import app
from api.routes import operations

client = TestClient(app)


@pytest.fixture(autouse=True)
def _disable_auth(monkeypatch):
    monkeypatch.setattr(app_mod, "_AUTH_REQUIRED", False)


@pytest.fixture(autouse=True)
def _allow_admin_operations(monkeypatch):
    monkeypatch.setattr(
        operations,
        "require_admin_user",
        lambda request: {"id": 1, "is_admin": True},
        raising=False,
    )


def test_pipeline_endpoint_starts_daily_pipeline_job(monkeypatch):
    captured: dict[str, object] = {}

    def fake_start_job(commands, label, stage_labels=None):
        captured["commands"] = commands
        captured["label"] = label
        captured["stage_labels"] = stage_labels
        return SimpleNamespace(id="job-pipeline")

    monkeypatch.setattr(operations, "start_job", fake_start_job)

    response = client.post(
        "/api/operations/pipeline",
        json={"date": "2026-03-14", "quick": True},
    )

    assert response.status_code == 200
    assert response.json() == {"job_id": "job-pipeline"}
    assert captured["commands"] == [
        [
            operations.PYTHON,
            "-m",
            "jobs.daily_discovery",
            "--quick",
            "--date",
            "2026-03-14",
        ]
    ]
    assert captured["label"] == "Daily Pipeline"
    assert captured["stage_labels"] is None


def test_pipeline_endpoint_supports_discovery_mode(monkeypatch):
    captured: dict[str, object] = {}

    def fake_start_job(commands, label, stage_labels=None):
        captured["commands"] = commands
        captured["label"] = label
        captured["stage_labels"] = stage_labels
        return SimpleNamespace(id="job-discovery")

    monkeypatch.setattr(operations, "start_job", fake_start_job)

    response = client.post(
        "/api/operations/pipeline",
        json={"date": "2026-03-14", "mode": "discovery"},
    )

    assert response.status_code == 200
    assert response.json() == {"job_id": "job-discovery"}
    assert captured["commands"] == [
        [
            operations.PYTHON,
            "-m",
            "jobs.daily_discovery",
            "--mode",
            "discovery",
            "--date",
            "2026-03-14",
        ]
    ]
    assert captured["label"] == "Daily Pipeline"


def test_pipeline_endpoint_rejects_invalid_mode(monkeypatch):
    started = {"called": False}

    def fake_start_job(commands, label, stage_labels=None):
        started["called"] = True
        return SimpleNamespace(id="job-invalid-mode")

    monkeypatch.setattr(operations, "start_job", fake_start_job)

    response = client.post(
        "/api/operations/pipeline",
        json={"date": "2026-03-14", "mode": "not-real"},
    )

    assert response.status_code == 422
    assert response.json() == {
        "detail": "Invalid pipeline mode: 'not-real'. Allowed modes: discovery, refresh"
    }
    assert started["called"] is False


def test_pipeline_endpoint_runs_when_admin_present(monkeypatch):
    captured: dict[str, object] = {}
    admin_calls: list[object] = []

    def fake_require_admin_user(request):
        admin_calls.append(request)
        return {"id": 1, "is_admin": True}

    def fake_start_job(commands, label, stage_labels=None):
        captured["commands"] = commands
        captured["label"] = label
        captured["stage_labels"] = stage_labels
        return SimpleNamespace(id="job-pipeline-admin")

    monkeypatch.setattr(
        operations,
        "require_admin_user",
        fake_require_admin_user,
        raising=False,
    )
    monkeypatch.setattr(operations, "start_job", fake_start_job)

    response = client.post(
        "/api/operations/pipeline",
        json={"date": "2026-03-14"},
    )

    assert response.status_code == 200
    assert response.json() == {"job_id": "job-pipeline-admin"}
    assert captured["commands"] == [
        [
            operations.PYTHON,
            "-m",
            "jobs.daily_discovery",
            "--date",
            "2026-03-14",
        ]
    ]
    assert len(admin_calls) == 1


def test_alert_rescue_starts_job_with_expected_default_flags(monkeypatch):
    captured: dict[str, object] = {}

    def fake_start_job(commands, label, stage_labels=None):
        captured["commands"] = commands
        captured["label"] = label
        captured["stage_labels"] = stage_labels
        return SimpleNamespace(id="job-alert-rescue")

    monkeypatch.setattr(operations, "start_job", fake_start_job)

    response = client.post("/api/operations/alerts/rescue", json={})

    assert response.status_code == 200
    assert response.json() == {"job_id": "job-alert-rescue"}
    assert captured["commands"] == [
        [
            operations.PYTHON,
            "-m",
            "engine.triage",
            "--rescue",
            "--days-back",
            "90",
            "--statuses",
            "pending",
            "medium",
            "noise",
            "--dry-run",
        ]
    ]
    assert captured["stage_labels"] is None


def test_alert_rescue_requires_admin(monkeypatch):
    def fake_require_admin_user(_request):
        raise HTTPException(status_code=403, detail="Forbidden")

    monkeypatch.setattr(
        operations,
        "require_admin_user",
        fake_require_admin_user,
        raising=False,
    )

    response = client.post("/api/operations/alerts/rescue", json={})

    assert response.status_code == 403
    assert response.json() == {"detail": "Forbidden"}


def test_tiktok_keyword_repair_starts_job_with_expected_flags(monkeypatch):
    captured: dict[str, object] = {}

    def fake_start_job(commands, label, stage_labels=None):
        captured["commands"] = commands
        captured["label"] = label
        captured["stage_labels"] = stage_labels
        return SimpleNamespace(id="job-tiktok-keyword-repair")

    monkeypatch.setattr(operations, "start_job", fake_start_job)

    response = client.post(
        "/api/operations/tiktok/keyword-repair",
        json={
            "scope": "existing_rows",
            "days_back": 21,
            "dry_run": True,
            "topic_ids": [3705, 3701],
        },
    )

    assert response.status_code == 200
    assert response.json() == {"job_id": "job-tiktok-keyword-repair"}
    assert captured["commands"] == [
        [
            operations.PYTHON,
            "-m",
            "scripts.backfill_tiktok_keywords",
            "--repair-batch",
            "--scope",
            "existing_rows",
            "--days-back",
            "21",
            "--topic-ids",
            "3705",
            "3701",
            "--dry-run",
        ]
    ]
    assert captured["label"] == "TikTok Keyword Repair"
    assert captured["stage_labels"] == ["Repairing TikTok keyword topic signals"]


def test_backfill_rejects_unknown_source():
    response = client.post("/api/operations/backfill/not-real", json={})

    assert response.status_code == 400
    assert response.json()["detail"] == "Unknown backfill source"


def test_kindle_scan_starts_two_stage_job_with_labels(monkeypatch):
    captured: dict[str, object] = {}

    def fake_start_job(commands, label, stage_labels=None):
        captured["commands"] = commands
        captured["label"] = label
        captured["stage_labels"] = stage_labels
        return SimpleNamespace(id="job-kindle")

    monkeypatch.setattr(operations, "start_job", fake_start_job)
    monkeypatch.setattr(
        operations,
        "_kindle_already_scanned_today",
        lambda category_id, top_n: None,
    )

    response = client.post(
        "/api/operations/kindle/scan",
        json={"category_id": 42, "top_n": 75},
    )

    assert response.status_code == 200
    assert response.json() == {"job_id": "job-kindle"}
    assert captured["commands"] == [
        [
            operations.PYTHON,
            "-m",
            "scripts.scan_kindle_categories",
            "--category-id",
            "42",
            "--top-n",
            "75",
            "--today-only",
            "--strict-today-only",
        ],
        [
            operations.PYTHON,
            "-m",
            "scripts.detect_kindle_spikes",
            "--category-id",
            "42",
        ],
    ]
    assert captured["label"] == "Kindle Scan + Detect"
    assert captured["stage_labels"] == [
        "Pulling Kindle rankings",
        "Detecting organic spikes",
    ]


def test_kindle_already_scanned_today_requires_80_percent_threshold(monkeypatch):
    monkeypatch.setattr(
        operations,
        "_safe_query",
        lambda sql, params=None: [{"cnt": 39}],
    )

    assert operations._kindle_already_scanned_today(42, 50) is None


def test_kindle_already_scanned_today_returns_skip_once_threshold_met(monkeypatch):
    monkeypatch.setattr(
        operations,
        "_safe_query",
        lambda sql, params=None: [{"cnt": 40}],
    )

    assert operations._kindle_already_scanned_today(42, 50) == {
        "already_scanned": True,
        "books_today": 40,
    }


def test_kindle_scan_skips_when_category_already_scanned(monkeypatch):
    monkeypatch.setattr(
        operations,
        "_kindle_already_scanned_today",
        lambda category_id, top_n: {"already_scanned": True, "books_today": 40},
    )

    response = client.post(
        "/api/operations/kindle/scan",
        json={"category_id": 42, "top_n": 50, "force": False},
    )

    assert response.status_code == 200
    assert response.json() == {
        "skipped": True,
        "reason": "Already scanned today",
        "already_scanned": True,
        "books_today": 40,
    }


def test_kindle_force_scan_bypasses_skip_check(monkeypatch):
    captured: dict[str, object] = {}

    def fake_start_job(commands, label, stage_labels=None):
        captured["commands"] = commands
        captured["label"] = label
        captured["stage_labels"] = stage_labels
        return SimpleNamespace(id="job-kindle-force")

    def should_not_run(*_args, **_kwargs):
        raise AssertionError("skip helper should not run when force=true")

    monkeypatch.setattr(operations, "_kindle_already_scanned_today", should_not_run)
    monkeypatch.setattr(operations, "start_job", fake_start_job)

    response = client.post(
        "/api/operations/kindle/scan",
        json={"category_id": 42, "top_n": 50, "force": True},
    )

    assert response.status_code == 200
    assert response.json() == {"job_id": "job-kindle-force"}
    assert captured["commands"] == [
        [
            operations.PYTHON,
            "-m",
            "scripts.scan_kindle_categories",
            "--category-id",
            "42",
            "--top-n",
            "50",
            "--today-only",
            "--strict-today-only",
            "--force",
        ],
        [
            operations.PYTHON,
            "-m",
            "scripts.detect_kindle_spikes",
            "--category-id",
            "42",
        ],
    ]


def test_tiktok_scan_skips_when_group_already_scanned(monkeypatch):
    monkeypatch.setattr(
        operations,
        "_tiktok_already_scanned_today",
        lambda group_id: {"already_scanned": True, "scanned": 1, "total": 1},
    )

    response = client.post(
        "/api/operations/tiktok/scan",
        json={"group_id": 7, "force": False},
    )

    assert response.status_code == 200
    assert response.json() == {
        "skipped": True,
        "reason": "Already scanned today",
        "already_scanned": True,
        "scanned": 1,
        "total": 1,
    }


def test_tiktok_scan_starts_two_stage_job_with_labels(monkeypatch):
    captured: dict[str, object] = {}

    def fake_start_job(commands, label, stage_labels=None):
        captured["commands"] = commands
        captured["label"] = label
        captured["stage_labels"] = stage_labels
        return SimpleNamespace(id="job-tiktok")

    monkeypatch.setattr(operations, "start_job", fake_start_job)
    monkeypatch.setattr(
        operations,
        "_tiktok_already_scanned_today",
        lambda group_id: None,
    )

    response = client.post(
        "/api/operations/tiktok/scan",
        json={"group_id": 7, "force": False},
    )

    assert response.status_code == 200
    assert response.json() == {"job_id": "job-tiktok"}
    assert captured["commands"] == [
        [
            operations.PYTHON,
            "-m",
            "scripts.scan_tiktok_hashtags",
            "--group-id",
            "7",
        ],
        [
            operations.PYTHON,
            "-m",
            "scripts.detect_tiktok_spikes",
            "--group-id",
            "7",
        ],
    ]
    assert captured["label"] == "TikTok Scan + Detect"
    assert captured["stage_labels"] == [
        "Pulling TikTok hashtag data",
        "Detecting TikTok spikes",
    ]


def test_instagram_already_scanned_today_requires_all_expected_hashtags(monkeypatch):
    def fake_query(sql, params=None):
        if "FROM instagram_hashtag_group WHERE id = %s" in sql:
            return [{"hashtags": ["romance", "bookstagram"]}]
        if "FROM instagram_hashtag_daily" in sql:
            return [{"hashtag": "romance"}]
        raise AssertionError(sql)

    monkeypatch.setattr(operations, "_safe_query", fake_query)

    assert operations._instagram_already_scanned_today(7) is None


def test_instagram_scan_skips_when_group_already_scanned(monkeypatch):
    monkeypatch.setattr(
        operations,
        "_instagram_already_scanned_today",
        lambda group_id: {"already_scanned": True, "scanned": 1, "total": 1},
    )

    response = client.post(
        "/api/operations/instagram/scan",
        json={"group_id": 7, "force": False},
    )

    assert response.status_code == 200
    assert response.json() == {
        "skipped": True,
        "reason": "Already scanned today",
        "already_scanned": True,
        "scanned": 1,
        "total": 1,
    }


def test_instagram_force_scan_bypasses_skip_check(monkeypatch):
    captured: dict[str, object] = {}

    def fake_start_job(commands, label, stage_labels=None):
        captured["commands"] = commands
        captured["label"] = label
        captured["stage_labels"] = stage_labels
        return SimpleNamespace(id="job-instagram-force")

    def should_not_run(*_args, **_kwargs):
        raise AssertionError("skip helper should not run when force=true")

    monkeypatch.setattr(operations, "_instagram_already_scanned_today", should_not_run)
    monkeypatch.setattr(operations, "start_job", fake_start_job)

    response = client.post(
        "/api/operations/instagram/scan",
        json={"group_id": 7, "force": True},
    )

    assert response.status_code == 200
    assert response.json() == {"job_id": "job-instagram-force"}
    assert captured["commands"] == [
        [
            operations.PYTHON,
            "-m",
            "scripts.scan_instagram_hashtags",
            "--group-id",
            "7",
        ],
        [
            operations.PYTHON,
            "-m",
            "scripts.detect_instagram_spikes",
            "--group-id",
            "7",
        ],
    ]


def test_job_status_returns_serialized_job_response(monkeypatch):
    fake_job = object()
    captured: dict[str, object] = {}

    def fake_get_job(job_id):
        captured["job_id"] = job_id
        return fake_job

    def fake_job_to_response(job, from_line=0):
        captured["job"] = job
        captured["from_line"] = from_line
        return {
            "id": "job-123",
            "label": "Example Job",
            "status": "running",
            "returncode": None,
            "started_at": 1.0,
            "ended_at": None,
            "lines": ["line 2"],
            "line_count": 2,
            "command_index": 1,
            "command_total": 2,
            "stage": "Working",
            "progress_current": 1,
            "progress_total": 2,
            "progress_message": "Halfway there",
            "eta_seconds": 5,
        }

    monkeypatch.setattr(operations, "get_job", fake_get_job)
    monkeypatch.setattr(operations, "job_to_response", fake_job_to_response)

    response = client.get("/api/jobs/job-123?from_line=1")

    assert response.status_code == 200
    assert response.json()["id"] == "job-123"
    assert response.json()["lines"] == ["line 2"]
    assert captured == {
        "job_id": "job-123",
        "job": fake_job,
        "from_line": 1,
    }


def test_job_cancel_invokes_cancel_on_job(monkeypatch):
    calls: list[str] = []
    fake_job = SimpleNamespace(cancel=lambda: calls.append("cancelled"))

    monkeypatch.setattr(operations, "get_job", lambda job_id: fake_job)

    response = client.post("/api/jobs/job-123/cancel")

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert calls == ["cancelled"]
