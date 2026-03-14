from types import SimpleNamespace

from fastapi.testclient import TestClient

from api.app import app
from api.routes import operations

client = TestClient(app)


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
