from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from api.helpers import PYTHON, _safe_query, get_job, job_to_response, start_job

router = APIRouter()


class PipelineRequest(BaseModel):
    date: str
    quick: bool = False


@router.post("/api/operations/pipeline")
def operations_pipeline(payload: PipelineRequest):
    cmd = [PYTHON, "-m", "jobs.daily_discovery", "--date", payload.date]
    if payload.quick:
        cmd.insert(3, "--quick")
    job = start_job([cmd], label="Daily Pipeline")
    return {"job_id": job.id}


class BackfillRequest(BaseModel):
    topic_id: Optional[int] = None


@router.post("/api/operations/backfill/{source}")
def operations_backfill(source: str, payload: BackfillRequest):
    allowed = {"wikipedia", "ao3", "goodreads", "tumblr", "youtube", "keepa"}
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
def operations_backfill_all(payload: BackfillRequest):
    sources = ["wikipedia", "ao3", "goodreads", "tumblr", "youtube", "keepa"]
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
def operations_backfill_gt(payload: GoogleTrendsBackfillRequest):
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
def operations_backfill_reddit(payload: RedditBackfillRequest):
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


@router.post("/api/operations/kindle/scan")
def operations_kindle_scan(payload: KindleScanRequest):
    scan_cmd = [PYTHON, "-m", "scripts.scan_kindle_categories"]
    if payload.category_id:
        scan_cmd += ["--category-id", str(payload.category_id)]
    else:
        scan_cmd.append("--all")
    scan_cmd += ["--top-n", str(payload.top_n)]
    scan_cmd.append("--today-only")

    detect_cmd = [PYTHON, "-m", "scripts.detect_kindle_spikes"]
    if payload.category_id:
        detect_cmd += ["--category-id", str(payload.category_id)]
    else:
        detect_cmd.append("--all")

    job = start_job([scan_cmd, detect_cmd], label="Kindle Scan + Detect")
    return {"job_id": job.id}


class KindleWarmupRequest(BaseModel):
    category_ids: list[int]
    top_n: int = 50


@router.post("/api/operations/kindle/warmup")
def operations_kindle_warmup(payload: KindleWarmupRequest):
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


class KindleDetectRequest(BaseModel):
    category_ids: list[int]
    corroborate: bool = False


@router.post("/api/operations/kindle/detect")
def operations_kindle_detect(payload: KindleDetectRequest):
    cmd = [PYTHON, "-m", "scripts.detect_kindle_spikes"]
    for cid in payload.category_ids:
        cmd += ["--category-id", str(cid)]
    if not payload.corroborate:
        cmd.append("--no-corroborate")
    job = start_job([cmd], label="Detect Kindle BSR spikes")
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
def operations_tiktok_scan(payload: TikTokScanRequest):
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

    job = start_job([scan_cmd, detect_cmd], label="TikTok Scan + Detect")
    return {"job_id": job.id}


class TikTokWarmupRequest(BaseModel):
    group_id: int


@router.post("/api/operations/tiktok/warmup")
def operations_tiktok_warmup(payload: TikTokWarmupRequest):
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


class InstagramScanRequest(BaseModel):
    group_id: Optional[int] = None


@router.post("/api/operations/instagram/scan")
def operations_instagram_scan(payload: InstagramScanRequest):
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


class BsrBacktestRequest(BaseModel):
    category_id: int
    top_n: int = 50
    start_date: str
    end_date: str
    step_days: int = 7
    skip_ingest: bool = False


@router.post("/api/operations/bsr-backtest")
def operations_bsr_backtest(payload: BsrBacktestRequest):
    cmd = [
        PYTHON,
        "-m",
        "scripts.backtest_bsr_detection",
        "--category-id",
        str(payload.category_id),
        "--top-n",
        str(payload.top_n),
        "--start-date",
        payload.start_date,
        "--end-date",
        payload.end_date,
        "--step-days",
        str(payload.step_days),
    ]
    if payload.skip_ingest:
        cmd.append("--skip-ingest")
    job = start_job([cmd], label="BSR Backtest")
    return {"job_id": job.id}


@router.post("/api/operations/migrate")
def operations_migrate():
    cmd = [
        "bash",
        "-c",
        "set -euo pipefail; for f in db/migrations/*.sql; do echo Applying $f ...;"
        ' psql "$DATABASE_URL"'
        ' < "$f"; done; echo All migrations applied.',
    ]
    job = start_job([cmd], label="Migrations")
    return {"job_id": job.id}


@router.post("/api/operations/seed-categories")
def operations_seed_categories():
    job = start_job(
        [[PYTHON, "-m", "scripts.seed_categories"]], label="Seed Categories"
    )
    return {"job_id": job.id}


@router.post("/api/operations/tests")
def operations_tests():
    job = start_job([[PYTHON, "-m", "pytest", "tests/", "-v"]], label="Tests")
    return {"job_id": job.id}


@router.post("/api/operations/arctic-shift")
def operations_arctic_shift(mode: str = Query("all")):
    cmd = [PYTHON, "-m", "scripts.ingest_arctic_shift", "--all"]
    if mode == "dedicated":
        cmd.append("--dedicated-only")
    elif mode == "broader":
        cmd.append("--broader-only")
    job = start_job([cmd], label=f"Arctic Shift ({mode})")
    return {"job_id": job.id}


# --- Jobs API ---


@router.get("/api/jobs/{job_id}")
def job_status(job_id: str, from_line: int = Query(0, ge=0)):
    job = get_job(job_id)
    return job_to_response(job, from_line=from_line)


@router.post("/api/jobs/{job_id}/cancel")
def job_cancel(job_id: str):
    job = get_job(job_id)
    job.cancel()
    return {"ok": True}
