from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from api.auth.dependencies import require_admin_user
from api.helpers import PYTHON, _safe_query
from api.jobs import get_job, job_to_response, start_job
from scripts.backfill_tiktok_keywords import MAX_REPAIR_DAYS_BACK

router = APIRouter()


class PipelineRequest(BaseModel):
    date: str
    quick: bool = False
    mode: Optional[str] = None


class AlertRescueRequest(BaseModel):
    days_back: int = 90
    statuses: list[str] = ["pending", "medium", "noise"]
    dry_run: bool = True
    send_notifications: bool = False
    refresh_corroboration: bool = False


_ALERT_RESCUE_ALLOWED_STATUSES = {"pending", "medium", "noise", "high"}
_TIKTOK_KEYWORD_REPAIR_SCOPES = {"tracked_topics", "existing_rows"}
_PIPELINE_API_MODES = {"discovery", "refresh"}


def _validated_alert_rescue_statuses(statuses: list[str]) -> list[str]:
    parsed = [
        status.strip().lower() for status in statuses if status and status.strip()
    ]
    if not parsed:
        raise HTTPException(status_code=422, detail="At least one status is required")
    invalid = sorted(
        {status for status in parsed if status not in _ALERT_RESCUE_ALLOWED_STATUSES}
    )
    if invalid:
        allowed = ", ".join(sorted(_ALERT_RESCUE_ALLOWED_STATUSES))
        invalid_text = ", ".join(invalid)
        raise HTTPException(
            status_code=422,
            detail=f"Invalid statuses: {invalid_text}. Allowed statuses: {allowed}",
        )
    return parsed


def _validated_tiktok_keyword_repair_scope(scope: str) -> str:
    parsed = scope.strip().lower()
    if parsed not in _TIKTOK_KEYWORD_REPAIR_SCOPES:
        allowed = ", ".join(sorted(_TIKTOK_KEYWORD_REPAIR_SCOPES))
        raise HTTPException(
            status_code=422,
            detail=f"Invalid scope: {scope}. Allowed scopes: {allowed}",
        )
    return parsed


def _validated_pipeline_mode(mode: str | None) -> str | None:
    parsed = (mode or "").strip().lower() or None
    if parsed is None:
        return None
    if parsed not in _PIPELINE_API_MODES:
        allowed = ", ".join(sorted(_PIPELINE_API_MODES))
        raise HTTPException(
            status_code=422,
            detail=f"Invalid pipeline mode: {mode!r}. Allowed modes: {allowed}",
        )
    return parsed


def _validated_positive_topic_ids(topic_ids: list[int]) -> list[int]:
    ordered: list[int] = []
    seen: set[int] = set()
    for topic_id in topic_ids:
        if topic_id <= 0:
            raise HTTPException(
                status_code=422,
                detail="Topic IDs must be positive integers",
            )
        if topic_id in seen:
            continue
        seen.add(topic_id)
        ordered.append(topic_id)
    return ordered


@router.post("/api/operations/pipeline")
def operations_pipeline(payload: PipelineRequest, request: Request):
    require_admin_user(request)
    try:
        date.fromisoformat(payload.date)
    except ValueError:
        raise HTTPException(
            status_code=422, detail=f"Invalid date format: {payload.date!r}"
        )
    cmd = [PYTHON, "-m", "jobs.daily_discovery", "--date", payload.date]
    mode = _validated_pipeline_mode(payload.mode)
    if mode and payload.quick:
        raise HTTPException(
            status_code=422,
            detail="Choose either quick mode or an explicit pipeline mode, not both.",
        )
    if mode:
        cmd.insert(3, "--mode")
        cmd.insert(4, mode)
    elif payload.quick:
        cmd.insert(3, "--quick")
    job = start_job([cmd], label="Daily Pipeline")
    return {"job_id": job.id}


class BackfillRequest(BaseModel):
    topic_id: Optional[int] = None


@router.post("/api/operations/backfill/{source}")
def operations_backfill(source: str, payload: BackfillRequest, request: Request):
    require_admin_user(request)
    allowed = {"wikipedia", "ao3", "goodreads", "tumblr", "keepa"}
    if source not in allowed:
        raise HTTPException(status_code=400, detail="Unknown backfill source")
    base = [PYTHON, "-m", f"scripts.backfill_{source}"]
    if payload.topic_id:
        base += ["--topic-id", str(payload.topic_id)]
    else:
        base.append("--all")
    job = start_job([base], label=f"Backfill {source}")
    return {"job_id": job.id}


@router.post("/api/operations/backfill/standard/all")
def operations_backfill_all(payload: BackfillRequest, request: Request):
    require_admin_user(request)
    sources = ["wikipedia", "ao3", "goodreads", "tumblr", "keepa"]
    commands = []
    for source in sources:
        cmd = [PYTHON, "-m", f"scripts.backfill_{source}"]
        if payload.topic_id:
            cmd += ["--topic-id", str(payload.topic_id)]
        else:
            cmd.append("--all")
        commands.append(cmd)
    job = start_job(commands, label="Backfill all standard sources")
    return {"job_id": job.id}


class GoogleTrendsBackfillRequest(BaseModel):
    topic_id: int
    keywords: list[str]
    rescore: bool = True


@router.post("/api/operations/backfill/google-trends")
def operations_backfill_gt(payload: GoogleTrendsBackfillRequest, request: Request):
    require_admin_user(request)
    if not payload.keywords:
        raise HTTPException(status_code=400, detail="At least one keyword required")
    cmd = [
        PYTHON,
        "-m",
        "scripts.backfill_google_trends",
        "--topic-id",
        str(payload.topic_id),
        "--keywords",
        *payload.keywords,
    ]
    if payload.rescore:
        cmd.append("--rescore")
    job = start_job([cmd], label="Backfill Google Trends")
    return {"job_id": job.id}


class RedditBackfillRequest(BaseModel):
    topic_id: int
    keywords: list[str]
    subreddits: list[str]
    rescore: bool = True


@router.post("/api/operations/backfill/reddit-mentions")
def operations_backfill_reddit(payload: RedditBackfillRequest, request: Request):
    require_admin_user(request)
    if not payload.keywords:
        raise HTTPException(status_code=400, detail="At least one keyword required")
    if not payload.subreddits:
        raise HTTPException(status_code=400, detail="At least one subreddit required")
    cmd = [
        PYTHON,
        "-m",
        "scripts.backfill_reddit_mentions",
        "--topic-id",
        str(payload.topic_id),
        "--keywords",
        *payload.keywords,
        "--subreddits",
        *payload.subreddits,
    ]
    if payload.rescore:
        cmd.append("--rescore")
    job = start_job([cmd], label="Backfill Reddit Mentions")
    return {"job_id": job.id}


class KindleScanRequest(BaseModel):
    category_id: Optional[int] = None
    top_n: int = 50
    force: bool = False


def _kindle_completion_threshold(top_n: int) -> int:
    import math

    return max(1, math.ceil(top_n * 0.8))


def _kindle_already_scanned_today(category_id: int | None, top_n: int) -> dict | None:
    threshold = _kindle_completion_threshold(top_n)

    if category_id:
        rows = _safe_query(
            "SELECT COUNT(*) AS cnt FROM kindle_ranking "
            "WHERE category_id = %s AND snapshot_date = CURRENT_DATE",
            [category_id],
        )
        cnt = rows[0]["cnt"] if rows else 0
        if cnt >= threshold:
            return {"already_scanned": True, "books_today": cnt}
        return None

    tracked = _safe_query(
        "SELECT id, category_name FROM kindle_category WHERE tracked = TRUE"
    )
    if not tracked:
        return None
    counts = _safe_query(
        "SELECT category_id, COUNT(*) AS cnt FROM kindle_ranking "
        "WHERE snapshot_date = CURRENT_DATE GROUP BY category_id"
    )
    count_by_cat = {r["category_id"]: r["cnt"] for r in counts} if counts else {}
    tracked_ids = {r["id"] for r in tracked}
    complete = {cid for cid in tracked_ids if count_by_cat.get(cid, 0) >= threshold}
    if tracked_ids.issubset(complete):
        return {
            "already_scanned": True,
            "scanned": len(complete),
            "total": len(tracked_ids),
        }
    return None


@router.post("/api/operations/kindle/scan")
def operations_kindle_scan(payload: KindleScanRequest, request: Request):
    require_admin_user(request)
    if not payload.force:
        cached = _kindle_already_scanned_today(payload.category_id, payload.top_n)
        if cached:
            return {"skipped": True, "reason": "Already scanned today", **cached}

    scan_cmd = [PYTHON, "-m", "scripts.scan_kindle_categories"]
    if payload.category_id:
        scan_cmd += ["--category-id", str(payload.category_id)]
    else:
        scan_cmd.append("--all")
    scan_cmd += ["--top-n", str(payload.top_n)]
    scan_cmd.append("--today-only")
    scan_cmd.append("--strict-today-only")
    if payload.force:
        scan_cmd.append("--force")

    detect_cmd = [PYTHON, "-m", "scripts.detect_kindle_spikes"]
    if payload.category_id:
        detect_cmd += ["--category-id", str(payload.category_id)]
    else:
        detect_cmd.append("--all")

    job = start_job(
        [scan_cmd, detect_cmd],
        label="Kindle Scan + Detect",
        stage_labels=[
            "Pulling Kindle rankings",
            "Detecting organic spikes",
        ],
    )
    return {"job_id": job.id}


class KindleWarmupRequest(BaseModel):
    category_ids: list[int]
    top_n: int = 50


@router.post("/api/operations/kindle/warmup")
def operations_kindle_warmup(payload: KindleWarmupRequest, request: Request):
    require_admin_user(request)
    commands = []
    for cid in payload.category_ids:
        commands.append(
            [
                PYTHON,
                "-m",
                "scripts.scan_kindle_categories",
                "--category-id",
                str(cid),
                "--top-n",
                str(payload.top_n),
            ]
        )
    job = start_job(commands, label="Kindle Warmup")
    return {"job_id": job.id}


class TikTokScanRequest(BaseModel):
    group_id: Optional[int] = None
    force: bool = False


def _group_fully_scanned_today(group_id: int) -> bool:
    group = _safe_query(
        "SELECT hashtags FROM tiktok_hashtag_group WHERE id = %s", [group_id]
    )
    if not group:
        return False
    expected = set(group[0].get("hashtags") or [])
    if not expected:
        return False
    hashtag_rows = _safe_query(
        "SELECT DISTINCT hashtag FROM tiktok_hashtag_daily WHERE group_id = %s AND snapshot_date = CURRENT_DATE",
        [group_id],
    )
    fetched = {r["hashtag"] for r in hashtag_rows} if hashtag_rows else set()
    return expected.issubset(fetched)


def _tiktok_already_scanned_today(group_id: int | None) -> dict | None:
    if group_id:
        if _group_fully_scanned_today(group_id):
            return {"already_scanned": True}
        return None

    groups = _safe_query(
        "SELECT id, hashtags FROM tiktok_hashtag_group WHERE tracked = TRUE"
    )
    if not groups:
        return None
    scanned = 0
    for g in groups:
        hashtag_rows = _safe_query(
            "SELECT DISTINCT hashtag FROM tiktok_hashtag_daily WHERE group_id = %s AND snapshot_date = CURRENT_DATE",
            [g["id"]],
        )
        fetched = {r["hashtag"] for r in hashtag_rows} if hashtag_rows else set()
        expected = set(g.get("hashtags") or [])
        if expected and expected.issubset(fetched):
            scanned += 1
    if scanned > 0 and scanned >= len(groups):
        return {
            "already_scanned": True,
            "scanned": scanned,
            "total": len(groups),
        }
    return None


@router.post("/api/operations/tiktok/scan")
def operations_tiktok_scan(payload: TikTokScanRequest, request: Request):
    require_admin_user(request)
    if not payload.force:
        cached = _tiktok_already_scanned_today(payload.group_id)
        if cached:
            return {"skipped": True, "reason": "Already scanned today", **cached}

    scan_cmd = [PYTHON, "-m", "scripts.scan_tiktok_hashtags"]
    if payload.group_id:
        scan_cmd += ["--group-id", str(payload.group_id)]
    else:
        scan_cmd.append("--all")

    detect_cmd = [PYTHON, "-m", "scripts.detect_tiktok_spikes"]
    if payload.group_id:
        detect_cmd += ["--group-id", str(payload.group_id)]
    else:
        detect_cmd.append("--all")

    job = start_job(
        [scan_cmd, detect_cmd],
        label="TikTok Scan + Detect",
        stage_labels=[
            "Pulling TikTok hashtag data",
            "Detecting TikTok spikes",
        ],
    )
    return {"job_id": job.id}


class TikTokWarmupRequest(BaseModel):
    group_id: int


@router.post("/api/operations/tiktok/warmup")
def operations_tiktok_warmup(payload: TikTokWarmupRequest, request: Request):
    require_admin_user(request)
    cmd = [
        PYTHON,
        "-m",
        "scripts.backfill_tiktok",
        "--group-id",
        str(payload.group_id),
        "--max-cursor",
        "200",
    ]
    job = start_job([cmd], label=f"TikTok Warmup group {payload.group_id}")
    return {"job_id": job.id}


class TikTokKeywordRepairRequest(BaseModel):
    scope: str = "tracked_topics"
    days_back: int = 30
    dry_run: bool = True
    topic_ids: list[int] = Field(default_factory=list)


@router.post("/api/operations/tiktok/keyword-repair")
def operations_tiktok_keyword_repair(
    payload: TikTokKeywordRepairRequest,
    request: Request,
):
    require_admin_user(request)
    scope = _validated_tiktok_keyword_repair_scope(payload.scope)
    topic_ids = _validated_positive_topic_ids(payload.topic_ids)
    if payload.days_back < 1 or payload.days_back > MAX_REPAIR_DAYS_BACK:
        raise HTTPException(
            status_code=422,
            detail=f"days_back must be between 1 and {MAX_REPAIR_DAYS_BACK}",
        )

    cmd = [
        PYTHON,
        "-m",
        "scripts.backfill_tiktok_keywords",
        "--repair-batch",
        "--scope",
        scope,
        "--days-back",
        str(payload.days_back),
    ]
    if topic_ids:
        cmd.extend(["--topic-ids", *[str(topic_id) for topic_id in topic_ids]])
    if payload.dry_run:
        cmd.append("--dry-run")

    job = start_job(
        [cmd],
        label="TikTok Keyword Repair",
        stage_labels=["Repairing TikTok keyword topic signals"],
    )
    return {"job_id": job.id}


class InstagramScanRequest(BaseModel):
    group_id: Optional[int] = None
    force: bool = False


def _ig_group_fully_scanned_today(group_id: int) -> bool:
    group = _safe_query(
        "SELECT hashtags FROM instagram_hashtag_group WHERE id = %s", [group_id]
    )
    if not group:
        return False
    expected = set(group[0].get("hashtags") or [])
    if not expected:
        return False
    rows = _safe_query(
        "SELECT DISTINCT hashtag FROM instagram_hashtag_daily "
        "WHERE group_id = %s AND snapshot_date = CURRENT_DATE",
        [group_id],
    )
    fetched = {r["hashtag"] for r in rows} if rows else set()
    return expected.issubset(fetched)


def _instagram_already_scanned_today(group_id: int | None) -> dict | None:
    if group_id:
        if _ig_group_fully_scanned_today(group_id):
            return {"already_scanned": True}
        return None

    groups = _safe_query(
        "SELECT id, hashtags FROM instagram_hashtag_group WHERE tracked = TRUE"
    )
    if not groups:
        return None
    scanned = 0
    for g in groups:
        rows = _safe_query(
            "SELECT DISTINCT hashtag FROM instagram_hashtag_daily "
            "WHERE group_id = %s AND snapshot_date = CURRENT_DATE",
            [g["id"]],
        )
        fetched = {r["hashtag"] for r in rows} if rows else set()
        expected = set(g.get("hashtags") or [])
        if expected and expected.issubset(fetched):
            scanned += 1
    if scanned > 0 and scanned >= len(groups):
        return {"already_scanned": True, "scanned": scanned, "total": len(groups)}
    return None


@router.post("/api/operations/instagram/scan")
def operations_instagram_scan(payload: InstagramScanRequest, request: Request):
    require_admin_user(request)
    if not payload.force:
        cached = _instagram_already_scanned_today(payload.group_id)
        if cached:
            return {"skipped": True, "reason": "Already scanned today", **cached}

    scan_cmd = [PYTHON, "-m", "scripts.scan_instagram_hashtags"]
    if payload.group_id:
        scan_cmd += ["--group-id", str(payload.group_id)]
    else:
        scan_cmd.append("--all")

    detect_cmd = [PYTHON, "-m", "scripts.detect_instagram_spikes"]
    if payload.group_id:
        detect_cmd += ["--group-id", str(payload.group_id)]
    else:
        detect_cmd.append("--all")

    job = start_job([scan_cmd, detect_cmd], label="Instagram Scan + Detect")
    return {"job_id": job.id}


@router.post("/api/operations/alerts/rescue")
def operations_alerts_rescue(payload: AlertRescueRequest, request: Request):
    require_admin_user(request)
    statuses = _validated_alert_rescue_statuses(payload.statuses)
    cmd = [
        PYTHON,
        "-m",
        "engine.triage",
        "--rescue",
        "--days-back",
        str(payload.days_back),
        "--statuses",
        *statuses,
    ]
    if payload.dry_run:
        cmd.append("--dry-run")
    elif not payload.send_notifications:
        cmd.append("--no-send-notifications")
    if payload.refresh_corroboration:
        cmd.append("--refresh-corroboration")
    job = start_job([cmd], label="Alert Rescue")
    return {"job_id": job.id}


# --- Jobs API ---


@router.get("/api/jobs/{job_id}")
def job_status(job_id: str, from_line: int = Query(0, ge=0)):
    job = get_job(job_id)
    return job_to_response(job, from_line=from_line)


@router.post("/api/jobs/{job_id}/cancel")
def job_cancel(job_id: str, request: Request):
    require_admin_user(request)
    job = get_job(job_id)
    job.cancel()
    return {"ok": True}
