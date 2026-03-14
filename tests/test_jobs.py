import pytest
from fastapi import HTTPException

from api import helpers


@pytest.fixture(autouse=True)
def reset_job_state():
    helpers._jobs.clear()
    yield
    helpers._jobs.clear()


def test_job_to_response_respects_from_line():
    job = helpers.Job(commands=[["echo", "hello"]], label="Example")
    job.lines = ["line 1", "line 2", "line 3"]
    job.command_index = 1
    job.command_total = 2
    job.stage = "Working"
    job.progress_current = 3
    job.progress_total = 5
    job.progress_message = "Almost there"
    job.eta_seconds = 12

    response = helpers.job_to_response(job, from_line=1)

    assert response.id == job.id
    assert response.label == "Example"
    assert response.lines == ["line 2", "line 3"]
    assert response.line_count == 3
    assert response.stage == "Working"
    assert response.progress_current == 3
    assert response.progress_total == 5
    assert response.progress_message == "Almost there"
    assert response.eta_seconds == 12


def test_start_job_rejects_when_max_concurrency_reached(monkeypatch):
    helpers._jobs["running-job"] = helpers.Job(commands=[["echo", "hi"]], label="Existing")
    monkeypatch.setattr(helpers, "MAX_CONCURRENT_JOBS", 1)

    with pytest.raises(HTTPException) as exc_info:
        helpers.start_job([["echo", "new"]], label="New")

    assert exc_info.value.status_code == 429
    assert "Too many concurrent jobs" in str(exc_info.value.detail)


def test_get_job_raises_404_for_missing_job():
    with pytest.raises(HTTPException) as exc_info:
        helpers.get_job("missing")

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "Job not found"
