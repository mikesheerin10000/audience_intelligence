import pytest
from fastapi import HTTPException

from api import helpers
from api import jobs


@pytest.fixture(autouse=True)
def reset_job_state():
    jobs._jobs.clear()
    yield
    jobs._jobs.clear()


def test_job_to_response_respects_from_line():
    job = jobs.Job(commands=[["echo", "hello"]], label="Example")
    job.lines = ["line 1", "line 2", "line 3"]
    job.command_index = 1
    job.command_total = 2
    job.stage = "Working"
    job.progress_current = 3
    job.progress_total = 5
    job.progress_message = "Almost there"
    job.eta_seconds = 12

    response = jobs.job_to_response(job, from_line=1)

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
    jobs._jobs["running-job"] = jobs.Job(commands=[["echo", "hi"]], label="Existing")
    monkeypatch.setattr(jobs, "MAX_CONCURRENT_JOBS", 1)

    with pytest.raises(HTTPException) as exc_info:
        jobs.start_job([["echo", "new"]], label="New")

    assert exc_info.value.status_code == 429
    assert "Too many concurrent jobs" in str(exc_info.value.detail)


def test_get_job_raises_404_for_missing_job():
    with pytest.raises(HTTPException) as exc_info:
        jobs.get_job("missing")

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "Job not found"


def test_job_api_is_available_from_api_jobs():
    from api.jobs import JobResponse, get_job, job_to_response, start_job

    assert JobResponse is not None
    assert get_job is not None
    assert job_to_response is not None
    assert start_job is not None


def test_helpers_module_keeps_db_wrappers_only():
    assert hasattr(helpers, "_safe_query")
    assert not hasattr(helpers, "start_job")
