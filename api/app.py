from __future__ import annotations

from datetime import date, timedelta
import json
import os
import subprocess
import threading
import time
import uuid
import sys
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from db.connection import execute_query, execute_write


app = FastAPI(title="Audience Intelligence API", version="0.2.0")

frontend_origin = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

PYTHON = sys.executable


# -----------------------------
# Helpers
# -----------------------------


def _safe_query(sql: str, params=None):
    try:
        return execute_query(sql, params)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Database error: {exc}") from exc


def _safe_write(sql: str, params=None):
    try:
        return execute_write(sql, params)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Database error: {exc}") from exc


# -----------------------------
# Job runner (for ops + backfills)
# -----------------------------


class Job:
    def __init__(self, commands: list[list[str]], label: str):
        self.id = uuid.uuid4().hex
        self.commands = commands
        self.label = label
        self.lines: list[str] = []
        self.status = "running"
        self.returncode: Optional[int] = None
        self.started_at = time.time()
        self.ended_at: Optional[float] = None
        self._lock = threading.Lock()

    def _append(self, line: str):
        with self._lock:
            self.lines.append(line)
            if len(self.lines) > 4000:
                self.lines = self.lines[-4000:]

    def cancel(self):
        with self._lock:
            if self.status != "running":
                return
            self._cancelled = True
            proc = getattr(self, "_current_proc", None)
        if proc is not None:
            try:
                proc.terminate()
            except OSError:
                pass
        self._append("Cancelled by user.")
        self.status = "cancelled"
        self.returncode = -15
        self.ended_at = time.time()

    def run(self):
        self._cancelled = False
        try:
            for idx, cmd in enumerate(self.commands, start=1):
                if getattr(self, "_cancelled", False):
                    return
                step_label = f"[{idx}/{len(self.commands)}]"
                self._append(f"{step_label} $ {' '.join(cmd)}")
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                self._current_proc = proc
                if proc.stdout is not None:
                    for line in proc.stdout:
                        self._append(line.rstrip())
                proc.wait()
                self._current_proc = None
                if getattr(self, "_cancelled", False):
                    return
                if proc.returncode != 0:
                    self.status = "error"
                    self.returncode = proc.returncode
                    self.ended_at = time.time()
                    return
            self.status = "complete"
            self.returncode = 0
            self.ended_at = time.time()
        except Exception as exc:  # pragma: no cover
            self._append(f"ERROR: {exc}")
            self.status = "error"
            self.returncode = 1
            self.ended_at = time.time()


_jobs: dict[str, Job] = {}
_jobs_lock = threading.Lock()


def start_job(commands: list[list[str]], label: str) -> Job:
    job = Job(commands=commands, label=label)
    with _jobs_lock:
        _jobs[job.id] = job
    thread = threading.Thread(target=job.run, daemon=True)
    thread.start()
    return job


def get_job(job_id: str) -> Job:
    with _jobs_lock:
        job = _jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


class JobResponse(BaseModel):
    id: str
    label: str
    status: str
    returncode: Optional[int]
    started_at: float
    ended_at: Optional[float]
    lines: list[str]
    line_count: int


def job_to_response(job: Job, from_line: int = 0) -> JobResponse:
    with job._lock:
        total = len(job.lines)
        lines = job.lines[from_line:]
    return JobResponse(
        id=job.id,
        label=job.label,
        status=job.status,
        returncode=job.returncode,
        started_at=job.started_at,
        ended_at=job.ended_at,
        lines=lines,
        line_count=total,
    )


# -----------------------------
# Core endpoints
# -----------------------------


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/summary")
def summary():
    last_run_rows = _safe_query("SELECT MAX(score_date) as d FROM topic_score")
    topic_count_rows = _safe_query("SELECT COUNT(*) as n FROM topic WHERE status = 'active'")

    last_date = last_run_rows[0]["d"] if last_run_rows else None
    active_topics = int(topic_count_rows[0]["n"]) if topic_count_rows else 0

    freshness_label = None
    days_ago = None
    if last_date:
        days_ago = (date.today() - last_date).days
        freshness_label = "today" if days_ago == 0 else f"{days_ago}d ago"

    return {
        "last_scored": last_date,
        "last_scored_days_ago": days_ago,
        "freshness_label": freshness_label,
        "active_topics": active_topics,
    }


# -----------------------------
# Topics
# -----------------------------


class CreateTopicRequest(BaseModel):
    title: str
    category: Optional[str] = None


@app.get("/api/topics")
def list_topics(
    status: Optional[str] = Query("active"),
    q: Optional[str] = Query(None),
):
    where = []
    params = []
    if status:
        where.append("t.status = %s")
        params.append(status)
    if q:
        where.append("(t.display_name ILIKE %s OR t.slug ILIKE %s)")
        params.extend([f"%{q}%", f"%{q}%"])

    where_sql = f"WHERE {' AND '.join(where)}" if where else ""
    sql = f"""
        SELECT t.id,
               t.slug,
               t.display_name,
               t.category,
               t.subcategory,
               t.status,
               t.tags,
               EXISTS (SELECT 1 FROM signal_snapshot ss WHERE ss.topic_id = t.id LIMIT 1) as has_signals
        FROM topic t
        {where_sql}
        ORDER BY t.display_name ASC
    """
    return {"items": _safe_query(sql, params)}


@app.post("/api/topics")
def create_topic(payload: CreateTopicRequest):
    from engine.topic_resolver import create_topic as create_topic_impl

    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Title required")

    topic_id = create_topic_impl(payload.title.strip(), category=payload.category)
    try:
        _safe_write(
            """
            INSERT INTO topic_watchlist (topic_id, is_active, added_at)
            VALUES (%s, TRUE, NOW())
            ON CONFLICT (topic_id) DO UPDATE
            SET is_active = TRUE
            """,
            [topic_id],
        )
    except Exception:
        pass
    return {"topic_id": topic_id}


@app.get("/api/topics/{topic_id:int}")
def get_topic(topic_id: int):
    rows = _safe_query(
        """
        SELECT id,
               slug,
               display_name,
               description,
               category,
               subcategory,
               tags,
               status,
               source_config,
               first_detected,
               updated_at
        FROM topic
        WHERE id = %s
        """,
        [topic_id],
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Topic not found")
    return rows[0]


@app.get("/api/topics/{topic_id:int}/scores")
def topic_scores(topic_id: int, days: int = Query(90, ge=7, le=3650)):
    start_date = date.today() - timedelta(days=days)
    rows = _safe_query(
        """
        SELECT score_date,
               composite_score,
               composite_rank,
               platform_count,
               platform_breadth_score,
               score_7d_change,
               score_30d_change,
               google_trends_velocity,
               reddit_velocity,
               kindle_velocity
        FROM topic_score
        WHERE topic_id = %s AND score_date >= %s
        ORDER BY score_date ASC
        """,
        [topic_id, start_date],
    )
    return {"items": rows}


@app.get("/api/topics/{topic_id:int}/metrics")
def topic_metrics(topic_id: int, days: int = Query(30, ge=7, le=3650)):
    start_date = date.today() - timedelta(days=days)
    rows = _safe_query(
        """
        SELECT source,
               metric_name,
               snapshot_date,
               metric_value,
               metadata
        FROM signal_snapshot
        WHERE topic_id = %s AND snapshot_date >= %s
        ORDER BY snapshot_date ASC
        """,
        [topic_id, start_date],
    )
    return {"items": rows}


@app.get("/api/topics/{topic_id:int}/latest-signals")
def topic_latest_signals(topic_id: int):
    rows = _safe_query(
        """
        SELECT source, metric_name, metric_value, metadata, snapshot_date
        FROM signal_snapshot
        WHERE topic_id = %s
          AND snapshot_date = (
              SELECT MAX(snapshot_date) FROM signal_snapshot WHERE topic_id = %s
          )
        ORDER BY source, metric_name
        """,
        [topic_id, topic_id],
    )
    return {"items": rows}


@app.get("/api/topics/{topic_id:int}/data-range")
def topic_data_range(topic_id: int):
    rows = _safe_query(
        """
        SELECT MIN(snapshot_date) as min_date, MAX(snapshot_date) as max_date
        FROM signal_snapshot WHERE topic_id = %s
        """,
        [topic_id],
    )
    if rows and rows[0].get("min_date"):
        return {"min_date": rows[0]["min_date"], "max_date": rows[0]["max_date"]}
    return {
        "min_date": date.today() - timedelta(days=90),
        "max_date": date.today(),
    }


@app.get("/api/topics/{topic_id:int}/reddit/communities")
def topic_reddit_communities(topic_id: int):
    rows = _safe_query(
        """
        SELECT rc.subreddit, rs.subscribers, rs.active_users,
               rs.posts_24h, rs.comments_24h, rs.avg_post_score, rs.snapshot_date
        FROM reddit_community rc
        LEFT JOIN LATERAL (
            SELECT * FROM reddit_snapshot
            WHERE community_id = rc.id
            ORDER BY snapshot_date DESC LIMIT 1
        ) rs ON TRUE
        WHERE rc.topic_id = %s AND rc.tracked = TRUE
        ORDER BY rs.subscribers DESC NULLS LAST
        """,
        [topic_id],
    )
    return {"items": rows}


@app.get("/api/topics/{topic_id:int}/reddit/history")
def topic_reddit_history(topic_id: int, days: int = Query(90, ge=7, le=3650)):
    rows = _safe_query(
        """
        SELECT rc.subreddit, rs.snapshot_date, rs.subscribers,
               rs.active_users, rs.posts_24h, rs.comments_24h
        FROM reddit_community rc
        JOIN reddit_snapshot rs ON rs.community_id = rc.id
        WHERE rc.topic_id = %s AND rs.snapshot_date >= %s
        ORDER BY rc.subreddit, rs.snapshot_date ASC
        """,
        [topic_id, date.today() - timedelta(days=days)],
    )
    return {"items": rows}


@app.get("/api/topics/{topic_id:int}/kindle/categories")
def topic_kindle_categories(topic_id: int):
    rows = _safe_query(
        """
        SELECT kc.category_name, kc.amazon_node_id
        FROM kindle_category kc
        WHERE kc.topic_id = %s AND kc.tracked = TRUE
        """,
        [topic_id],
    )
    return {"items": rows}


@app.get("/api/topics/{topic_id:int}/fandom-profile")
def topic_fandom_profile(topic_id: int):
    rows = _safe_query(
        """
        SELECT profile_json, generated_at, model_used
        FROM fandom_profile WHERE topic_id = %s
        """,
        [topic_id],
    )
    return rows[0] if rows else {}


@app.get("/api/topics/{topic_id:int}/adaptations")
def topic_adaptations(topic_id: int):
    rows = _safe_query(
        """
        SELECT * FROM adaptation_signal
        WHERE topic_id = %s
        ORDER BY published_date DESC
        """,
        [topic_id],
    )
    return {"items": rows}


@app.get("/api/topics/{topic_id:int}/watchlist")
def topic_watchlist_state(topic_id: int):
    if not watchlist_supported():
        return {"is_active": False}
    rows = _safe_query(
        "SELECT is_active FROM topic_watchlist WHERE topic_id = %s",
        [topic_id],
    )
    if not rows:
        return {"is_active": False}
    return {"is_active": bool(rows[0].get("is_active"))}


class WatchlistStateRequest(BaseModel):
    active: bool


@app.post("/api/topics/{topic_id:int}/watchlist")
def topic_watchlist_set(topic_id: int, payload: WatchlistStateRequest):
    if not watchlist_supported():
        return {"ok": False}
    if payload.active:
        _safe_write(
            """
            INSERT INTO topic_watchlist (topic_id, is_active, added_at)
            VALUES (%s, TRUE, NOW())
            ON CONFLICT (topic_id) DO UPDATE
            SET is_active = TRUE
            """,
            [topic_id],
        )
    else:
        _safe_write(
            "UPDATE topic_watchlist SET is_active = FALSE WHERE topic_id = %s",
            [topic_id],
        )
    return {"ok": True}


@app.post("/api/topics/{topic_id:int}/setup")
def topic_setup(topic_id: int):
    commands = [
        [PYTHON, "-m", "scripts.resolve_sources", str(topic_id)],
        [PYTHON, "-m", "scripts.investigate", str(topic_id)],
    ]
    job = start_job(commands, label=f"Set up topic {topic_id}")
    return {"job_id": job.id}


@app.post("/api/topics/{topic_id:int}/resolve")
def topic_resolve(topic_id: int):
    job = start_job([[PYTHON, "-m", "scripts.resolve_sources", str(topic_id)]], label=f"Resolve sources {topic_id}")
    return {"job_id": job.id}


@app.post("/api/topics/{topic_id:int}/investigate")
def topic_investigate(topic_id: int):
    job = start_job([[PYTHON, "-m", "scripts.investigate", str(topic_id)]], label=f"Investigate sources {topic_id}")
    return {"job_id": job.id}


# -----------------------------
# Watchlist + Daily Brief helpers
# -----------------------------


METRIC_COLUMNS = {
    ("wikipedia", "page_views"): "Wiki views/day",
    ("reddit", "posts_per_day_avg"): "Reddit posts/day",
    ("google_trends", "interest_over_time"): "Google interest",
    ("ao3", "new_works"): "AO3 works/mo",
    ("goodreads", "new_reviews_sampled"): "GR reviews/mo",
    ("tumblr", "posts_per_day"): "Tumblr posts/day",
}


def watchlist_supported() -> bool:
    try:
        _ = _safe_query("SELECT 1 FROM topic_watchlist LIMIT 1")
        return True
    except Exception:
        return False


def bootstrap_watchlist_from_kindle_topics():
    if not watchlist_supported():
        return
    try:
        existing = _safe_query("SELECT COUNT(*) as n FROM topic_watchlist WHERE is_active = TRUE")
        if existing and int(existing[0].get("n") or 0) > 0:
            return
    except Exception:
        return

    try:
        kindle_topics = _safe_query(
            """
            SELECT id
            FROM topic
            WHERE status = 'active'
              AND (
                (source_config->'keepa'->'asins') IS NOT NULL
                OR EXISTS (
                    SELECT 1 FROM signal_snapshot ss
                    WHERE ss.topic_id = topic.id AND ss.source = 'kindle'
                    LIMIT 1
                )
              )
            ORDER BY updated_at DESC
            """
        )
        for r in kindle_topics:
            _safe_write(
                """
                INSERT INTO topic_watchlist (topic_id, is_active, added_at)
                VALUES (%s, TRUE, NOW())
                ON CONFLICT (topic_id) DO UPDATE
                SET is_active = TRUE
                """,
                [r["id"]],
            )
    except Exception:
        return


@app.get("/api/watchlist/status")
def watchlist_status():
    return {"supported": watchlist_supported()}


@app.post("/api/watchlist/bootstrap")
def watchlist_bootstrap():
    bootstrap_watchlist_from_kindle_topics()
    return {"ok": True}


@app.get("/api/watchlist/topics")
def watchlist_topics(kindle_only: bool = Query(True)):
    if not watchlist_supported():
        return {"items": []}
    where_kindle = ""
    if kindle_only:
        where_kindle = """
          AND (
            (t.source_config->'keepa'->'asins') IS NOT NULL
            OR EXISTS (
                SELECT 1 FROM signal_snapshot ss
                WHERE ss.topic_id = t.id AND ss.source = 'kindle'
                LIMIT 1
            )
          )
        """
    rows = _safe_query(
        f"""
        SELECT tw.topic_id as id,
               t.display_name,
               t.status,
               t.source_config,
               EXISTS (SELECT 1 FROM signal_snapshot ss WHERE ss.topic_id = t.id LIMIT 1) as has_signals,
               tw.sort_order,
               tw.last_seen_snapshot_date,
               tw.last_seen_at
        FROM topic_watchlist tw
        JOIN topic t ON t.id = tw.topic_id
        WHERE tw.is_active = TRUE
          AND t.status = 'active'
          {where_kindle}
        ORDER BY tw.sort_order ASC, t.display_name ASC
        """
    )
    return {"items": rows}


@app.get("/api/topics/active-list")
def active_topics(kindle_only: bool = Query(True)):
    where_kindle = ""
    if kindle_only:
        where_kindle = """
          AND (
            (t.source_config->'keepa'->'asins') IS NOT NULL
            OR EXISTS (
                SELECT 1 FROM signal_snapshot ss
                WHERE ss.topic_id = t.id AND ss.source = 'kindle'
                LIMIT 1
            )
          )
        """
    rows = _safe_query(
        f"""
        SELECT t.id,
               t.display_name,
               t.status,
               t.source_config,
               EXISTS (SELECT 1 FROM signal_snapshot ss WHERE ss.topic_id = t.id LIMIT 1) as has_signals
        FROM topic t
        WHERE t.status = 'active'
          {where_kindle}
        ORDER BY t.display_name ASC
        """
    )
    return {"items": rows}


class WatchlistUpdate(BaseModel):
    topic_ids: list[int] = Field(default_factory=list)


@app.post("/api/watchlist/add")
def watchlist_add(payload: WatchlistUpdate):
    if not watchlist_supported():
        return {"ok": False}
    for topic_id in payload.topic_ids:
        _safe_write(
            """
            INSERT INTO topic_watchlist (topic_id, is_active, added_at)
            VALUES (%s, TRUE, NOW())
            ON CONFLICT (topic_id) DO UPDATE
            SET is_active = TRUE
            """,
            [topic_id],
        )
    return {"ok": True}


@app.post("/api/watchlist/remove")
def watchlist_remove(payload: WatchlistUpdate):
    if not watchlist_supported():
        return {"ok": False}
    if payload.topic_ids:
        _safe_write(
            "UPDATE topic_watchlist SET is_active = FALSE WHERE topic_id = ANY(%s)",
            [payload.topic_ids],
        )
    return {"ok": True}


@app.post("/api/watchlist/clear")
def watchlist_clear(payload: WatchlistUpdate):
    if not watchlist_supported():
        return {"ok": False}
    if payload.topic_ids:
        _safe_write(
            "UPDATE topic_watchlist SET is_active = FALSE WHERE topic_id = ANY(%s)",
            [payload.topic_ids],
        )
    else:
        _safe_write("UPDATE topic_watchlist SET is_active = FALSE WHERE is_active = TRUE")
    return {"ok": True}


@app.post("/api/watchlist/mark-seen")
def watchlist_mark_seen(payload: WatchlistUpdate):
    if not watchlist_supported() or not payload.topic_ids:
        return {"ok": False}
    _safe_write(
        """
        UPDATE topic_watchlist tw
        SET last_seen_snapshot_date = s.max_date,
            last_seen_at = NOW()
        FROM (
            SELECT topic_id, MAX(snapshot_date) as max_date
            FROM signal_snapshot
            WHERE topic_id = ANY(%s)
            GROUP BY topic_id
        ) s
        WHERE tw.topic_id = s.topic_id
          AND tw.topic_id = ANY(%s)
          AND tw.is_active = TRUE
        """,
        [payload.topic_ids, payload.topic_ids],
    )
    _safe_write(
        """
        UPDATE topic_watchlist
        SET last_seen_at = NOW()
        WHERE topic_id = ANY(%s)
          AND is_active = TRUE
          AND last_seen_at IS NULL
        """,
        [payload.topic_ids],
    )
    return {"ok": True}


@app.get("/api/daily-brief/metrics")
def daily_brief_metrics(topic_ids: str, days: int = Query(7, ge=1, le=30)):
    ids = [int(x) for x in topic_ids.split(",") if x.strip().isdigit()]
    if not ids:
        return {
            "latest_metrics": [],
            "prior_metrics": [],
            "kindle_bsr_now": {},
            "kindle_bsr_prior": {},
            "latest_scores": {},
            "latest_snapshot_dates": {},
            "alerts": [],
            "alerted_topics": [],
        }

    latest_rows = _safe_query(
        """
        SELECT DISTINCT ON (ss.topic_id, ss.source, ss.metric_name)
               ss.topic_id, t.display_name, ss.source, ss.metric_name,
               ss.metric_value, ss.snapshot_date
        FROM signal_snapshot ss
        JOIN topic t ON t.id = ss.topic_id
        WHERE ss.topic_id = ANY(%s)
          AND t.status = 'active'
          AND ss.metric_name IN (
            'page_views', 'posts_per_day_avg', 'interest_over_time',
            'new_works', 'new_reviews_sampled', 'posts_per_day'
          )
        ORDER BY ss.topic_id, ss.source, ss.metric_name, ss.snapshot_date DESC
        """,
        [ids],
    )

    cutoff = date.today() - timedelta(days=max(14, days * 2))
    target = date.today() - timedelta(days=days)
    prior_rows = _safe_query(
        """
        SELECT DISTINCT ON (ss.topic_id, ss.source, ss.metric_name)
               ss.topic_id, ss.source, ss.metric_name,
               ss.metric_value, ss.snapshot_date
        FROM signal_snapshot ss
        JOIN topic t ON t.id = ss.topic_id
        WHERE ss.topic_id = ANY(%s)
          AND t.status = 'active'
          AND ss.metric_name IN (
            'page_views', 'posts_per_day_avg', 'interest_over_time',
            'new_works', 'new_reviews_sampled', 'posts_per_day'
          )
          AND ss.snapshot_date <= %s
          AND ss.snapshot_date >= %s
        ORDER BY ss.topic_id, ss.source, ss.metric_name, ss.snapshot_date DESC
        """,
        [ids, target, cutoff],
    )

    latest_scores_rows = _safe_query(
        """
        WITH latest AS (
            SELECT DISTINCT ON (topic_id)
                   topic_id, score_date, composite_score, composite_rank, platform_count
            FROM topic_score
            WHERE topic_id = ANY(%s)
            ORDER BY topic_id, score_date DESC
        ),
        prior AS (
            SELECT l.topic_id,
                   (
                     SELECT ts.composite_score
                     FROM topic_score ts
                     WHERE ts.topic_id = l.topic_id
                       AND ts.score_date <= l.score_date - (%s * INTERVAL '1 day')
                     ORDER BY ts.score_date DESC
                     LIMIT 1
                   ) AS score_prior
            FROM latest l
        )
        SELECT l.*, p.score_prior,
               CASE
                 WHEN p.score_prior IS NULL THEN NULL
                 ELSE (l.composite_score - p.score_prior)
               END AS score_change,
               CASE
                 WHEN p.score_prior IS NULL OR p.score_prior = 0 THEN NULL
                 ELSE (l.composite_score - p.score_prior) / p.score_prior
               END AS score_change_pct
        FROM latest l
        JOIN prior p ON p.topic_id = l.topic_id
        """,
        [ids, days],
    )
    latest_scores = {r["topic_id"]: r for r in latest_scores_rows}

    latest_snapshot_rows = _safe_query(
        """
        SELECT topic_id, MAX(snapshot_date) as max_date
        FROM signal_snapshot
        WHERE topic_id = ANY(%s)
        GROUP BY topic_id
        """,
        [ids],
    )
    latest_snapshot_dates = {r["topic_id"]: r["max_date"] for r in latest_snapshot_rows}

    kindle_now_rows = _safe_query(
        """
        SELECT topic_id, MIN(metric_value) as best_bsr
        FROM signal_snapshot
        WHERE topic_id = ANY(%s)
          AND source = 'kindle' AND metric_name LIKE 'bsr_%%'
          AND metric_name NOT LIKE '%%_cat_%%'
          AND snapshot_date = (
              SELECT MAX(snapshot_date) FROM signal_snapshot WHERE source = 'kindle'
          )
        GROUP BY topic_id
        """,
        [ids],
    )
    kindle_prior_rows = _safe_query(
        """
        WITH latest AS (
            SELECT MAX(snapshot_date) as d FROM signal_snapshot WHERE source = 'kindle'
        )
        SELECT topic_id, MIN(metric_value) as best_bsr
        FROM signal_snapshot, latest
        WHERE topic_id = ANY(%s)
          AND source = 'kindle' AND metric_name LIKE 'bsr_%%'
          AND metric_name NOT LIKE '%%_cat_%%'
          AND snapshot_date <= latest.d - INTERVAL '7 days'
          AND snapshot_date >= latest.d - INTERVAL '14 days'
        GROUP BY topic_id
        """,
        [ids],
    )

    alerts, alerted_topics = build_metric_alerts(latest_rows, prior_rows, kindle_now_rows, kindle_prior_rows)

    return {
        "latest_metrics": latest_rows,
        "prior_metrics": prior_rows,
        "kindle_bsr_now": {r["topic_id"]: r["best_bsr"] for r in kindle_now_rows},
        "kindle_bsr_prior": {r["topic_id"]: r["best_bsr"] for r in kindle_prior_rows},
        "latest_scores": latest_scores,
        "latest_snapshot_dates": latest_snapshot_dates,
        "alerts": alerts,
        "alerted_topics": list(alerted_topics),
    }


@app.get("/api/daily-brief/inbox")
def daily_brief_inbox(limit: int = Query(20, ge=1, le=100)):
    inbox = _safe_query(
        """
        SELECT a.id, a.status, a.detected_date, a.bsr_current, a.bsr_30d_avg, a.bsr_improvement,
               a.asin, a.topic_id,
               kb.title, kb.author,
               kc.category_name
        FROM kindle_bsr_alert a
        JOIN kindle_book kb ON kb.id = a.book_id
        JOIN kindle_category kc ON kc.id = a.category_id
        WHERE a.status IN ('new', 'investigating')
        ORDER BY a.status ASC, a.detected_date DESC, a.bsr_improvement DESC NULLS LAST
        LIMIT %s
        """,
        [limit],
    )
    gt = _safe_query(
        """
        SELECT topic_title, growth_label, query_category, discovery_date
        FROM google_trends_discovery
        WHERE topic_id IS NULL
        ORDER BY discovery_date DESC
        LIMIT %s
        """,
        [min(limit, 20)],
    )
    yt = _safe_query(
        """
        SELECT video_title as topic_title, search_query as query_category, discovery_date
        FROM youtube_discovery
        WHERE topic_id IS NULL
        ORDER BY discovery_date DESC
        LIMIT %s
        """,
        [min(limit, 20)],
    )
    return {"kindle": inbox, "google_trends": gt, "youtube": yt}


class SparklineRequest(BaseModel):
    topic_id: int
    source: str
    metric_name: str
    days: int = 90


@app.post("/api/metrics/sparkline")
def sparkline(payload: SparklineRequest):
    rows = _safe_query(
        """
        SELECT snapshot_date, metric_value
        FROM signal_snapshot
        WHERE topic_id = %s AND source = %s AND metric_name = %s
          AND snapshot_date >= %s
        ORDER BY snapshot_date ASC
        """,
        [payload.topic_id, payload.source, payload.metric_name, date.today() - timedelta(days=payload.days)],
    )
    return {"items": rows}


def _fmt(val: float) -> str:
    if val is None:
        return "-"
    if val >= 10000:
        return f"{val:,.0f}"
    if val >= 100:
        return f"{val:,.0f}"
    if val >= 1:
        return f"{val:.1f}"
    return f"{val:.2f}"


def build_metric_alerts(latest_rows, prior_rows, kindle_now, kindle_prior):
    latest_map = {(r["topic_id"], r["source"], r["metric_name"]): r for r in latest_rows}
    prior_map = {(r["topic_id"], r["source"], r["metric_name"]): r for r in prior_rows}

    kindle_now_map = {r["topic_id"]: float(r["best_bsr"]) for r in kindle_now if r.get("best_bsr") is not None}
    kindle_prior_map = {r["topic_id"]: float(r["best_bsr"]) for r in kindle_prior if r.get("best_bsr") is not None}

    topic_names = {r["topic_id"]: r.get("display_name") for r in latest_rows}

    alerts = []
    alerted_topics = set()

    for (tid, source, metric), curr in latest_map.items():
        name = topic_names.get(tid, f"Topic {tid}")
        curr_val = float(curr["metric_value"]) if curr["metric_value"] is not None else None
        if curr_val is None or curr_val == 0:
            continue

        prev = prior_map.get((tid, source, metric))
        if prev and prev["metric_value"] is not None:
            prev_val = float(prev["metric_value"])
            if prev_val > 0 and curr_val / prev_val >= 2.0:
                col_label = METRIC_COLUMNS.get((source, metric), f"{source}/{metric}")
                alerts.append(
                    {
                        "type": "score_spike",
                        "topic_id": tid,
                        "headline": f"{name}: {col_label} {_fmt(curr_val)}, was {_fmt(prev_val)}",
                        "detail": f"{curr_val / prev_val:.1f}x increase over 7 days",
                    }
                )
                alerted_topics.add(tid)
        elif prev is None:
            col_label = METRIC_COLUMNS.get((source, metric), f"{source}/{metric}")
            alerts.append(
                {
                    "type": "new_platform",
                    "topic_id": tid,
                    "headline": f"{name}: new signal on {source.replace('_', ' ').title()}",
                    "detail": f"{col_label}: {_fmt(curr_val)}",
                }
            )
            alerted_topics.add(tid)

    try:
        breakouts = _safe_query(
            """
            SELECT ss.topic_id, t.display_name
            FROM signal_snapshot ss
            JOIN topic t ON t.id = ss.topic_id
            WHERE ss.metric_name = 'breakout_flag'
              AND ss.source = 'google_trends'
              AND (ss.metric_value >= 1 OR ss.metadata->>'growth_label' = 'Breakout')
              AND ss.snapshot_date >= %s
              AND t.status = 'active'
            """,
            [date.today() - timedelta(days=7)],
        )
        for b in breakouts:
            alerts.append(
                {
                    "type": "breakout",
                    "topic_id": b["topic_id"],
                    "headline": f"{b['display_name']}: Google Trends BREAKOUT",
                    "detail": "Search interest flagged as breakout in the last 7 days",
                }
            )
            alerted_topics.add(b["topic_id"])
    except Exception:
        pass

    for tid, bsr_now in kindle_now_map.items():
        bsr_prev = kindle_prior_map.get(tid)
        if bsr_prev and bsr_prev > 0 and bsr_now < bsr_prev * 0.5:
            name = topic_names.get(tid, f"Topic {tid}")
            alerts.append(
                {
                    "type": "score_spike",
                    "topic_id": tid,
                    "headline": f"{name}: Kindle BSR improved to #{bsr_now:,.0f}",
                    "detail": f"Was #{bsr_prev:,.0f} a week ago ({(1 - bsr_now / bsr_prev) * 100:.0f}% improvement)",
                }
            )
            alerted_topics.add(tid)

    return alerts, alerted_topics


# -----------------------------
# Kindle Discovery
# -----------------------------


@app.get("/api/kindle/alerts")
def kindle_alerts(
    status: str = Query("new"),
    max_age_days: int = Query(None),
    sort: str = Query("detected_date_desc"),
):
    clauses = ["a.status = %s"]
    params: list = [status]
    if max_age_days is not None:
        clauses.append("a.detected_date >= CURRENT_DATE - %s * interval '1 day'")
        params.append(max_age_days)
    order = "a.bsr_improvement DESC" if sort == "bsr_improvement_desc" else "a.detected_date DESC"
    rows = _safe_query(
        f"""
        SELECT a.*, kb.title, kb.author, kb.kindle_unlimited,
               kc.category_name, kc.amazon_node_id
        FROM kindle_bsr_alert a
        JOIN kindle_book kb ON kb.id = a.book_id
        JOIN kindle_category kc ON kc.id = a.category_id
        WHERE {" AND ".join(clauses)}
        ORDER BY {order}
        """,
        params,
    )
    return {"items": rows}


@app.get("/api/kindle/alerts/counts")
def kindle_alert_counts(max_age_days: int = Query(None)):
    age_filter = ""
    params: list = []
    if max_age_days is not None:
        age_filter = "WHERE detected_date >= CURRENT_DATE - %s * interval '1 day'"
        params.append(max_age_days)
    rows = _safe_query(
        f"""
        SELECT status, COUNT(*) as count
        FROM kindle_bsr_alert
        {age_filter}
        GROUP BY status
        """,
        params or None,
    )
    last_scan_rows = _safe_query("SELECT MAX(detected_date) as last_scan FROM kindle_bsr_alert")
    result = {r["status"]: r["count"] for r in rows}
    result["_last_scan_date"] = last_scan_rows[0]["last_scan"] if last_scan_rows else None
    return result


class AlertStatusRequest(BaseModel):
    status: str


@app.post("/api/kindle/alerts/{alert_id}/status")
def kindle_alert_update(alert_id: int, payload: AlertStatusRequest):
    _safe_write(
        "UPDATE kindle_bsr_alert SET status = %s, updated_at = NOW() WHERE id = %s",
        [payload.status, alert_id],
    )
    return {"ok": True}


class TrackAlertRequest(BaseModel):
    auto_setup: bool = False


@app.post("/api/kindle/alerts/{alert_id}/track")
def kindle_alert_track(alert_id: int, payload: TrackAlertRequest):
    from engine.topic_resolver import create_topic as create_topic_impl

    rows = _safe_query(
        """
        SELECT a.*, kb.title, kb.author, kc.category_name
        FROM kindle_bsr_alert a
        JOIN kindle_book kb ON kb.id = a.book_id
        JOIN kindle_category kc ON kc.id = a.category_id
        WHERE a.id = %s
        """,
        [alert_id],
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Alert not found")
    alert = rows[0]

    topic_id = create_topic_impl(alert["title"], category="Books")
    asin_config = {alert["asin"]: alert["title"]}
    _safe_write(
        """
        UPDATE topic
        SET source_config = COALESCE(source_config, '{}'::jsonb)
            || jsonb_build_object('keepa', jsonb_build_object('asins', %s::jsonb))
        WHERE id = %s
        """,
        [json.dumps(asin_config), topic_id],
    )
    try:
        _safe_write(
            """
            INSERT INTO topic_watchlist (topic_id, is_active, added_at)
            VALUES (%s, TRUE, NOW())
            ON CONFLICT (topic_id) DO UPDATE
            SET is_active = TRUE
            """,
            [topic_id],
        )
    except Exception:
        pass

    _safe_write(
        "UPDATE kindle_bsr_alert SET status = 'promoted', topic_id = %s, updated_at = NOW() WHERE id = %s",
        [topic_id, alert_id],
    )

    job_id = None
    if payload.auto_setup:
        commands = [
            [PYTHON, "-m", "scripts.resolve_sources", str(topic_id)],
            [PYTHON, "-m", "scripts.investigate", str(topic_id)],
        ]
        job = start_job(commands, label=f"Auto-setup topic {topic_id}")
        job_id = job.id

    return {"topic_id": topic_id, "job_id": job_id}


@app.get("/api/kindle/bsr-timeline")
def kindle_bsr_timeline(book_id: int, category_id: int):
    rows = _safe_query(
        """
        SELECT snapshot_date, bsr, price, rank_position
        FROM kindle_ranking
        WHERE book_id = %s AND category_id = %s AND bsr IS NOT NULL
        ORDER BY snapshot_date ASC
        """,
        (book_id, category_id),
    )
    return {"items": rows}


@app.get("/api/kindle/categories")
def kindle_categories():
    rows = _safe_query(
        """
        SELECT DISTINCT ON (kc.category_name)
               kc.id, kc.amazon_node_id, kc.category_name, kc.parent_path, kc.category_path, kc.tracked
        FROM kindle_category kc
        LEFT JOIN kindle_ranking kr ON kr.category_id = kc.id
        WHERE kc.category_name NOT LIKE 'cat\\_%%'
        GROUP BY kc.id, kc.amazon_node_id, kc.category_name, kc.parent_path, kc.category_path, kc.tracked
        ORDER BY kc.category_name ASC, COUNT(kr.id) DESC
        """
    )
    return {"items": rows}


@app.get("/api/kindle/categories/tracked")
def kindle_categories_tracked():
    rows = _safe_query(
        """
        SELECT id, category_name, amazon_node_id
        FROM kindle_category
        WHERE tracked = TRUE
        ORDER BY category_name
        """
    )
    return {"items": rows}


class SetTrackedRequest(BaseModel):
    track_ids: list[int] = Field(default_factory=list)
    untrack_ids: list[int] = Field(default_factory=list)


@app.post("/api/kindle/categories/set-tracked")
def kindle_set_tracked(payload: SetTrackedRequest):
    if payload.track_ids:
        _safe_write("UPDATE kindle_category SET tracked = TRUE WHERE id = ANY(%s)", [payload.track_ids])
    if payload.untrack_ids:
        _safe_write("UPDATE kindle_category SET tracked = FALSE WHERE id = ANY(%s)", [payload.untrack_ids])
    return {"ok": True}


@app.get("/api/kindle/categories/history")
def kindle_category_history():
    rows = _safe_query(
        """
        SELECT kc.id, kc.category_name, kc.amazon_node_id,
               COUNT(DISTINCT kr.snapshot_date) as days_with_data
        FROM kindle_category kc
        LEFT JOIN kindle_ranking kr ON kr.category_id = kc.id
        WHERE kc.tracked = TRUE
        GROUP BY kc.id, kc.category_name, kc.amazon_node_id
        ORDER BY kc.category_name
        """
    )
    return {"items": rows}


@app.get("/api/kindle/categories/stats")
def kindle_category_stats():
    rows = _safe_query(
        """
        SELECT kc.id, kc.category_name, kc.amazon_node_id, kc.tracked,
               COUNT(DISTINCT kr.book_id) as books_tracked,
               COUNT(DISTINCT CASE WHEN kr.snapshot_date >= CURRENT_DATE - INTERVAL '7 days'
                     THEN kr.book_id END) as books_recent,
               COUNT(DISTINCT kr.snapshot_date) as days_with_data,
               MIN(kr.snapshot_date) as first_scan,
               MAX(kr.snapshot_date) as last_scan
        FROM kindle_category kc
        LEFT JOIN kindle_ranking kr ON kr.category_id = kc.id
        GROUP BY kc.id, kc.category_name, kc.amazon_node_id
        ORDER BY kc.tracked DESC, kc.category_name
        """
    )
    return {"items": rows}


# -----------------------------
# Discoveries (GT/YT)
# -----------------------------


class DiscoveryTrackRequest(BaseModel):
    title: str


@app.post("/api/discoveries/google-trends/track")
def track_google_trends(payload: DiscoveryTrackRequest):
    from engine.topic_resolver import create_topic as create_topic_impl

    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Title required")
    topic_id = create_topic_impl(payload.title.strip())
    try:
        _safe_write(
            """
            INSERT INTO topic_watchlist (topic_id, is_active, added_at)
            VALUES (%s, TRUE, NOW())
            ON CONFLICT (topic_id) DO UPDATE
            SET is_active = TRUE
            """,
            [topic_id],
        )
    except Exception:
        pass
    _safe_write(
        "UPDATE google_trends_discovery SET topic_id = %s WHERE topic_title = %s AND topic_id IS NULL",
        [topic_id, payload.title],
    )
    return {"topic_id": topic_id}


@app.post("/api/discoveries/youtube/track")
def track_youtube(payload: DiscoveryTrackRequest):
    from engine.topic_resolver import create_topic as create_topic_impl

    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="Title required")
    topic_id = create_topic_impl(payload.title.strip()[:120])
    try:
        _safe_write(
            """
            INSERT INTO topic_watchlist (topic_id, is_active, added_at)
            VALUES (%s, TRUE, NOW())
            ON CONFLICT (topic_id) DO UPDATE
            SET is_active = TRUE
            """,
            [topic_id],
        )
    except Exception:
        pass
    return {"topic_id": topic_id}


# -----------------------------
# Operations + Backfills (jobs)
# -----------------------------


class PipelineRequest(BaseModel):
    date: str
    quick: bool = False


@app.post("/api/operations/pipeline")
def operations_pipeline(payload: PipelineRequest):
    cmd = [PYTHON, "-m", "jobs.daily_discovery", "--date", payload.date]
    if payload.quick:
        cmd.insert(3, "--quick")
    job = start_job([cmd], label="Daily Pipeline")
    return {"job_id": job.id}


class BackfillRequest(BaseModel):
    topic_id: Optional[int] = None


@app.post("/api/operations/backfill/{source}")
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


@app.post("/api/operations/backfill/standard/all")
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


@app.post("/api/operations/backfill/google-trends")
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


@app.post("/api/operations/backfill/reddit-mentions")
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


@app.post("/api/operations/kindle/scan")
def operations_kindle_scan(payload: KindleScanRequest):
    scan_cmd = [PYTHON, "-m", "scripts.scan_kindle_categories"]
    if payload.category_id:
        scan_cmd += ["--category-id", str(payload.category_id)]
    else:
        scan_cmd.append("--all")
    scan_cmd += ["--top-n", str(payload.top_n)]

    detect_cmd = [PYTHON, "-m", "scripts.detect_kindle_spikes"]
    if payload.category_id:
        detect_cmd += ["--category-id", str(payload.category_id)]
    else:
        detect_cmd.append("--all")
    detect_cmd.append("--no-corroborate")

    job = start_job([scan_cmd, detect_cmd], label="Kindle Scan + Detect")
    return {"job_id": job.id}


class KindleWarmupRequest(BaseModel):
    category_ids: list[int]
    top_n: int = 50


@app.post("/api/operations/kindle/warmup")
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


@app.post("/api/operations/kindle/detect")
def operations_kindle_detect(payload: KindleDetectRequest):
    cmd = [PYTHON, "-m", "scripts.detect_kindle_spikes"]
    for cid in payload.category_ids:
        cmd += ["--category-id", str(cid)]
    if not payload.corroborate:
        cmd.append("--no-corroborate")
    job = start_job([cmd], label="Detect Kindle BSR spikes")
    return {"job_id": job.id}


class BsrBacktestRequest(BaseModel):
    category_id: int
    top_n: int = 50
    start_date: str
    end_date: str
    step_days: int = 7
    skip_ingest: bool = False


@app.post("/api/operations/bsr-backtest")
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


@app.post("/api/operations/migrate")
def operations_migrate():
    cmd = [
        "bash",
        "-c",
        "set -euo pipefail; for f in db/migrations/*.sql; do echo Applying $f ...; psql postgresql://fandom:fandom@localhost:5432/fandom_radar < \"$f\"; done; echo All migrations applied.",
    ]
    job = start_job([cmd], label="Migrations")
    return {"job_id": job.id}


@app.post("/api/operations/seed-categories")
def operations_seed_categories():
    job = start_job([[PYTHON, "-m", "scripts.seed_categories"]], label="Seed Categories")
    return {"job_id": job.id}


@app.post("/api/operations/tests")
def operations_tests():
    job = start_job([[PYTHON, "-m", "pytest", "tests/", "-v"]], label="Tests")
    return {"job_id": job.id}


@app.post("/api/operations/arctic-shift")
def operations_arctic_shift(mode: str = Query("all")):
    cmd = [PYTHON, "-m", "scripts.ingest_arctic_shift", "--all"]
    if mode == "dedicated":
        cmd.append("--dedicated-only")
    elif mode == "broader":
        cmd.append("--broader-only")
    job = start_job([cmd], label=f"Arctic Shift ({mode})")
    return {"job_id": job.id}


# -----------------------------
# Jobs API
# -----------------------------


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str, from_line: int = Query(0, ge=0)):
    job = get_job(job_id)
    return job_to_response(job, from_line=from_line)


@app.post("/api/jobs/{job_id}/cancel")
def job_cancel(job_id: str):
    job = get_job(job_id)
    job.cancel()
    return {"ok": True}


# -----------------------------
# Source Health
# -----------------------------


@app.get("/api/source-health")
def source_health():
    target_date = date.today()
    sources = ["google_trends", "youtube", "reddit", "kindle", "tiktok", "trade_press"]
    stats = {}
    for source in sources:
        rows = _safe_query(
            """
            SELECT COUNT(*) as record_count,
                   MAX(captured_at) as last_capture
            FROM signal_snapshot
            WHERE source = %s AND snapshot_date = %s
            """,
            [source, target_date],
        )
        stats[source] = rows[0] if rows else {"record_count": 0, "last_capture": None}

    gt = _safe_query(
        "SELECT COUNT(*) as cnt FROM google_trends_discovery WHERE discovery_date = %s",
        [target_date],
    )
    yt = _safe_query(
        "SELECT COUNT(*) as cnt FROM youtube_discovery WHERE discovery_date = %s",
        [target_date],
    )
    topic_counts = _safe_query("SELECT status, COUNT(*) as cnt FROM topic GROUP BY status")
    coverage = {
        "gt_categories": (_safe_query("SELECT COUNT(DISTINCT query_category) as cnt FROM google_trends_discovery")[0]["cnt"]),
        "yt_queries": (_safe_query("SELECT COUNT(DISTINCT search_query) as cnt FROM youtube_discovery")[0]["cnt"]),
        "reddit_subs": (_safe_query("SELECT COUNT(*) as cnt FROM reddit_community WHERE tracked = TRUE")[0]["cnt"]),
        "kindle_cats": (_safe_query("SELECT COUNT(*) as cnt FROM kindle_category WHERE tracked = TRUE")[0]["cnt"]),
    }
    return {
        "source_stats": stats,
        "discovery_counts": {
            "google_trends": gt[0]["cnt"] if gt else 0,
            "youtube": yt[0]["cnt"] if yt else 0,
        },
        "topic_counts": {r["status"]: r["cnt"] for r in topic_counts} if topic_counts else {},
        "coverage": coverage,
    }


@app.get("/api/sources/health")
def source_health_compat():
    return source_health()


# -----------------------------
# Config
# -----------------------------


@app.get("/api/config/discovery")
def discovery_config():
    from config.categories import TREND_CATEGORIES, META_SUBREDDITS

    return {
        "trend_categories": TREND_CATEGORIES,
        "meta_subreddits": META_SUBREDDITS,
    }


@app.get("/api/system/api-keys")
def system_api_keys():
    keys = {
        "KEEPA_API_KEY": os.getenv("KEEPA_API_KEY"),
        "TUMBLR_API_KEY": os.getenv("TUMBLR_API_KEY"),
        "YOUTUBE_API_KEY": os.getenv("YOUTUBE_API_KEY"),
        "SERPAPI_KEY": os.getenv("SERPAPI_KEY"),
        "ANTHROPIC_API_KEY": os.getenv("ANTHROPIC_API_KEY"),
    }
    missing = [k for k, v in keys.items() if not v]
    return {"missing": missing}


# -----------------------------
# Settings + Source Config
# -----------------------------


@app.get("/api/config/scoring")
def scoring_config():
    from config.scoring_weights import SOURCE_WEIGHTS, BREADTH_MULTIPLIERS

    return {
        "source_weights": SOURCE_WEIGHTS,
        "breadth_multipliers": BREADTH_MULTIPLIERS,
    }


@app.get("/api/config/search-queries")
def search_queries():
    from config.categories import TREND_CATEGORIES, GENRE_SEARCH_QUERIES

    return {
        "trend_categories": TREND_CATEGORIES,
        "genre_search_queries": GENRE_SEARCH_QUERIES,
    }


@app.get("/api/topics/manage")
def manage_topics():
    rows = _safe_query(
        """
        SELECT id, slug, display_name, category, status, aliases, first_detected
        FROM topic ORDER BY display_name
        """
    )
    return {"items": rows}


class TopicStatusRequest(BaseModel):
    status: str


@app.post("/api/topics/{topic_id:int}/status")
def update_topic_status(topic_id: int, payload: TopicStatusRequest):
    _safe_write(
        "UPDATE topic SET status = %s, updated_at = NOW() WHERE id = %s",
        [payload.status, topic_id],
    )
    return {"ok": True}


class TopicAliasRequest(BaseModel):
    alias: str


@app.post("/api/topics/{topic_id:int}/aliases")
def add_topic_alias(topic_id: int, payload: TopicAliasRequest):
    if not payload.alias.strip():
        raise HTTPException(status_code=400, detail="Alias required")
    _safe_write(
        "UPDATE topic SET aliases = array_append(aliases, %s), updated_at = NOW() WHERE id = %s",
        [payload.alias.strip(), topic_id],
    )
    return {"ok": True}


@app.get("/api/source-config/coverage")
def source_config_coverage():
    import json as _json

    ALL_SOURCES = [
        "wikipedia",
        "ao3",
        "goodreads",
        "tumblr",
        "youtube",
        "keepa",
        "kindle",
        "reddit",
        "google_trends",
    ]
    SOURCE_LABELS = {
        "wikipedia": "Wiki",
        "ao3": "AO3",
        "goodreads": "GR",
        "tumblr": "Tumblr",
        "youtube": "YT",
        "keepa": "Keepa",
        "kindle": "Kindle",
        "reddit": "Reddit",
        "google_trends": "GTrends",
    }

    topics = _safe_query(
        "SELECT id, display_name, source_config FROM topic WHERE status = 'active' ORDER BY id"
    )
    snapshot_sources = _safe_query(
        """
        SELECT topic_id, source, COUNT(*) as cnt
        FROM signal_snapshot
        WHERE topic_id IN (SELECT id FROM topic WHERE status = 'active')
        GROUP BY topic_id, source
        """
    )
    has_data = {}
    for r in snapshot_sources:
        has_data.setdefault(r["topic_id"], set()).add(r["source"])

    kindle_linked = _safe_query(
        "SELECT DISTINCT topic_id FROM kindle_category WHERE topic_id IS NOT NULL"
    )
    kindle_topics = {r["topic_id"] for r in kindle_linked}

    reddit_linked = _safe_query(
        "SELECT DISTINCT topic_id FROM reddit_community WHERE topic_id IS NOT NULL"
    )
    reddit_topics = {r["topic_id"] for r in reddit_linked}

    rows = []
    for t in topics:
        tid = t["id"]
        sc = t.get("source_config") or {}
        if isinstance(sc, str):
            sc = _json.loads(sc)

        row = {"topic_id": tid, "topic": f"{t['display_name']} ({tid})", "sources": {}}
        for src in ALL_SOURCES:
            data_sources = has_data.get(tid, set())
            if src == "kindle":
                has = tid in kindle_topics or "kindle" in data_sources
                configured = tid in kindle_topics or "keepa" in sc
            elif src == "reddit":
                has = tid in reddit_topics or "reddit" in data_sources
                configured = tid in reddit_topics
            elif src == "google_trends":
                has = "google_trends" in data_sources
                configured = has
            else:
                has = src in data_sources
                configured = src in sc

            if has:
                status = "Data"
            elif configured:
                status = "Configured"
            else:
                status = "---"
            row["sources"][SOURCE_LABELS[src]] = status
        rows.append(row)
    return {"items": rows, "labels": list(SOURCE_LABELS.values())}


@app.get("/api/source-config/topics")
def source_config_topics():
    from scripts.sync_topic_config import load_yaml

    try:
        data = load_yaml()
    except FileNotFoundError:
        return {"items": []}
    items = []
    for slug, entry in data.items():
        items.append(
            {
                "slug": slug,
                "display_name": entry.get("display_name"),
                "topic_id": entry.get("topic_id"),
                "entry": entry,
            }
        )
    return {"items": items}


@app.get("/api/source-config/topic/{slug}")
def source_config_topic(slug: str):
    import yaml
    from scripts.sync_topic_config import load_yaml

    try:
        data = load_yaml()
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="YAML file not found")
    if slug not in data:
        raise HTTPException(status_code=404, detail="Topic not found")
    topic_yaml = yaml.dump(
        {slug: data[slug]},
        default_flow_style=False,
        allow_unicode=True,
        sort_keys=False,
        width=120,
    )
    return {"yaml_text": topic_yaml}


class SourceConfigUpdateRequest(BaseModel):
    yaml_text: str


@app.post("/api/source-config/topic")
def source_config_update(payload: SourceConfigUpdateRequest):
    import yaml
    from scripts.sync_topic_config import load_yaml, save_yaml, sync_single_topic

    parsed = yaml.safe_load(payload.yaml_text)
    if not isinstance(parsed, dict) or len(parsed) != 1:
        raise HTTPException(status_code=400, detail="YAML must contain exactly one top-level key")

    try:
        data = load_yaml()
    except FileNotFoundError:
        data = {}
    new_slug = list(parsed.keys())[0]
    new_entry = parsed[new_slug]
    if "topic_id" not in new_entry or "display_name" not in new_entry:
        raise HTTPException(status_code=400, detail="Missing required fields: topic_id, display_name")

    data[new_slug] = new_entry
    save_yaml(data)
    sync_single_topic(new_slug, new_entry)
    return {"ok": True, "slug": new_slug}


@app.post("/api/source-config/export")
def source_config_export():
    from scripts.sync_topic_config import export_from_db, YAML_PATH

    export_from_db()
    return {"ok": True, "path": str(YAML_PATH)}


# -----------------------------
# Backtests
# -----------------------------


BACKTEST_TOPICS = {
    636: {
        "name": "Heated Rivalry",
        "genre": "M/M Romance",
        "inflection": "Show premiered Nov 2025",
        "inflection_date": "2025-11-28",
    },
    637: {
        "name": "Fourth Wing",
        "genre": "Fantasy/Romance",
        "inflection": "Amazon adaptation announced Oct 2023",
        "inflection_date": "2023-10-15",
        "start_date": "2022-09-01",
    },
    638: {
        "name": "ACOTAR",
        "genre": "Fantasy/Romance",
        "inflection": "Hulu announced Mar 2021",
        "inflection_date": "2021-03-01",
        "start_date": "2015-05-01",
    },
    639: {
        "name": "The Last of Us",
        "genre": "Gaming/TV",
        "inflection": "HBO show announced Mar 2020",
        "inflection_date": "2020-03-05",
    },
    640: {
        "name": "Daisy Jones & The Six",
        "genre": "Historical Fiction",
        "inflection": "Show premiered Mar 2023",
        "inflection_date": "2023-03-03",
    },
    641: {
        "name": "The Queen's Gambit",
        "genre": "Chess/Drama",
        "inflection": "Netflix miniseries Oct 2020",
        "inflection_date": "2020-10-23",
    },
    642: {
        "name": "The Witcher",
        "genre": "Fantasy/Gaming",
        "inflection": "Netflix series Dec 2019",
        "inflection_date": "2019-12-20",
    },
    643: {
        "name": "Salt Fat Acid Heat",
        "genre": "Food/Cooking",
        "inflection": "Netflix docuseries Oct 2018",
        "inflection_date": "2018-10-11",
    },
    644: {
        "name": "The Home Edit",
        "genre": "Home/Organization",
        "inflection": "Netflix show Sep 2020",
        "inflection_date": "2020-09-09",
    },
    645: {
        "name": "Virgin River",
        "genre": "Contemporary Romance",
        "inflection": "Netflix series Dec 2019",
        "inflection_date": "2019-12-06",
    },
    646: {
        "name": "It Ends With Us",
        "genre": "Contemporary Romance",
        "inflection": "Film released Aug 2024",
        "inflection_date": "2024-08-09",
    },
    647: {
        "name": "Bridgerton",
        "genre": "Historical Romance",
        "inflection": "Netflix series Dec 2020",
        "inflection_date": "2020-12-25",
    },
}


@app.get("/api/backtests/topics")
def backtest_topics():
    return {"items": [{"topic_id": k, **v} for k, v in BACKTEST_TOPICS.items()]}


@app.get("/api/backtests/{topic_id:int}")
def backtest_topic(topic_id: int):
    if topic_id not in BACKTEST_TOPICS:
        raise HTTPException(status_code=404, detail="Topic not found")

    def series(sql: str, params=None):
        return _safe_query(sql, params)

    broader = series(
        """
        SELECT ss1.snapshot_date,
               ss1.metric_value as posts_per_day,
               COALESCE(ss2.metric_value, 0) as comments_per_post
        FROM signal_snapshot ss1
        LEFT JOIN signal_snapshot ss2
          ON ss1.topic_id = ss2.topic_id
          AND ss1.snapshot_date = ss2.snapshot_date
          AND ss2.source = 'reddit'
          AND ss2.metric_name = 'comments_per_post_avg'
        WHERE ss1.topic_id = %s
          AND ss1.source = 'reddit'
          AND ss1.metric_name = 'posts_per_day_avg'
        ORDER BY ss1.snapshot_date ASC
        """,
        [topic_id],
    )

    dedicated = series(
        """
        SELECT ss1.snapshot_date,
               ss1.metric_value as posts_per_day,
               COALESCE(ss2.metric_value, 0) as comments_per_post
        FROM signal_snapshot ss1
        LEFT JOIN signal_snapshot ss2
          ON ss1.topic_id = ss2.topic_id
          AND ss1.snapshot_date = ss2.snapshot_date
          AND ss2.source = 'reddit'
          AND ss2.metric_name = 'dedicated_comments_per_post'
        WHERE ss1.topic_id = %s
          AND ss1.source = 'reddit'
          AND ss1.metric_name = 'dedicated_posts_per_day'
        ORDER BY ss1.snapshot_date ASC
        """,
        [topic_id],
    )

    google_trends = series(
        """
        SELECT snapshot_date, metric_value as interest
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'google_trends'
          AND metric_name = 'interest_over_time'
        ORDER BY snapshot_date ASC
        """,
        [topic_id],
    )

    wikipedia = series(
        """
        SELECT snapshot_date, metric_value as views
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'wikipedia'
          AND metric_name = 'page_views'
        ORDER BY snapshot_date ASC
        """,
        [topic_id],
    )

    ao3 = series(
        """
        SELECT snapshot_date, metric_value as new_works
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'ao3'
          AND metric_name = 'new_works'
        ORDER BY snapshot_date ASC
        """,
        [topic_id],
    )

    goodreads = series(
        """
        SELECT snapshot_date, metric_value as reviews
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'goodreads'
          AND metric_name = 'new_reviews_sampled'
        ORDER BY snapshot_date ASC
        """,
        [topic_id],
    )

    tumblr = series(
        """
        SELECT snapshot_date, metric_value as posts
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'tumblr'
          AND metric_name = 'posts_per_day'
        ORDER BY snapshot_date ASC
        """,
        [topic_id],
    )

    kindle = series(
        """
        SELECT snapshot_date, MIN(metric_value) as best_bsr
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'kindle'
          AND metric_name LIKE 'bsr_%%'
          AND metric_name NOT LIKE '%%_cat_%%'
        GROUP BY snapshot_date
        ORDER BY snapshot_date ASC
        """,
        [topic_id],
    )

    kindle_categories = series(
        """
        SELECT DISTINCT metadata->>'category_id' as cat_id,
               metadata->>'category_name' as cat_name,
               COUNT(*) as n
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'kindle'
          AND metric_name LIKE '%%_cat_%%'
          AND metadata->>'category_id' IS NOT NULL
        GROUP BY metadata->>'category_id', metadata->>'category_name'
        ORDER BY n DESC
        """,
        [topic_id],
    )

    gr_stats_rows = series(
        """
        SELECT metric_name, metric_value
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'goodreads'
          AND metric_name IN ('total_ratings', 'total_reviews', 'avg_rating')
        ORDER BY snapshot_date DESC
        """,
        [topic_id],
    )
    gr_stats = {r["metric_name"]: r["metric_value"] for r in gr_stats_rows} if gr_stats_rows else {}

    return {
        "meta": BACKTEST_TOPICS[topic_id],
        "series": {
            "broader": broader,
            "dedicated": dedicated,
            "google_trends": google_trends,
            "wikipedia": wikipedia,
            "ao3": ao3,
            "goodreads": goodreads,
            "tumblr": tumblr,
            "kindle": kindle,
        },
        "kindle_categories": kindle_categories,
        "goodreads_stats": gr_stats,
    }


@app.get("/api/backtests/{topic_id:int}/kindle-category")
def backtest_kindle_category(topic_id: int, cat_id: str):
    rows = _safe_query(
        """
        SELECT snapshot_date, MIN(metric_value) as best_bsr
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'kindle'
          AND metric_name LIKE %s
        GROUP BY snapshot_date
        ORDER BY snapshot_date ASC
        """,
        [topic_id, f"%_cat_{cat_id}"],
    )
    return {"items": rows}


# -----------------------------
# Time Machine
# -----------------------------


@app.get("/api/time-machine/categories")
def time_machine_categories():
    rows = _safe_query(
        """
        SELECT kc.id, kc.category_name, kc.category_path,
               MIN(kr.snapshot_date) as min_date,
               MAX(kr.snapshot_date) as max_date,
               COUNT(DISTINCT kr.snapshot_date) as days_with_data,
               COUNT(DISTINCT kr.book_id) as books_tracked
        FROM kindle_category kc
        JOIN kindle_ranking kr ON kr.category_id = kc.id
        GROUP BY kc.id, kc.category_name, kc.category_path
        HAVING COUNT(DISTINCT kr.snapshot_date) >= 90
        ORDER BY COUNT(DISTINCT kr.snapshot_date) DESC
        """
    )
    items = []
    for r in rows:
        items.append({
            "id": r["id"],
            "category_name": r["category_name"],
            "category_path": r["category_path"],
            "min_date": str(r["min_date"]),
            "max_date": str(r["max_date"]),
            "days_with_data": r["days_with_data"],
            "books_tracked": r["books_tracked"],
        })
    return {"items": items}


@app.get("/api/time-machine/category/{category_id}/date-range")
def time_machine_date_range(category_id: int):
    row = _safe_query(
        "SELECT MIN(snapshot_date) as min_date, MAX(snapshot_date) as max_date FROM kindle_ranking WHERE category_id = %s",
        [category_id],
    )
    min_date = row[0]["min_date"] if row and row[0]["min_date"] else None
    max_date = row[0]["max_date"] if row and row[0]["max_date"] else None

    notable_dates = []
    alert_dates = _safe_query(
        """
        SELECT DISTINCT detected_date
        FROM kindle_bsr_alert
        WHERE category_id = %s
        ORDER BY detected_date
        """,
        [category_id],
    )
    for r in alert_dates:
        notable_dates.append({"date": str(r["detected_date"]), "label": f"BSR spike {r['detected_date']}"})

    return {
        "date_range": {"min": str(min_date) if min_date else None, "max": str(max_date) if max_date else None},
        "notable_dates": notable_dates,
    }


@app.get("/api/time-machine/category/{category_id}/detect")
def time_machine_detect(category_id: int, as_of: str = Query(...)):
    from engine.bsr_detector import detect_bsr_spikes_all_subcategories

    as_of_date = date.fromisoformat(as_of)
    alerts = detect_bsr_spikes_all_subcategories(category_id, as_of_date)

    for alert in alerts:
        alert["detected_date"] = str(alert["detected_date"])
        topic_link = _safe_query(
            "SELECT topic_id FROM kindle_bsr_alert WHERE asin = %s AND topic_id IS NOT NULL LIMIT 1",
            [alert["asin"]],
        )
        alert["topic_id"] = topic_link[0]["topic_id"] if topic_link else None

    return {"alerts": alerts}


@app.get("/api/time-machine/book/{book_id}/bsr-timeline")
def time_machine_bsr_timeline(book_id: int, category_id: int = Query(...), as_of: str = Query(...)):
    from engine.bsr_detector import get_book_bsr_history

    as_of_date = date.fromisoformat(as_of)
    history = get_book_bsr_history(book_id, category_id, as_of_date, days=90)

    timeline = [
        {"snapshot_date": str(r["snapshot_date"]), "bsr": int(r["bsr"]), "price": float(r["price"]) if r.get("price") else None}
        for r in history
    ]
    return {"timeline": timeline}


@app.get("/api/time-machine/{topic_id}/signals")
def time_machine_signals(topic_id: int, as_of: str = Query(...), days: int = Query(90)):
    from engine.spike_detector import compute_all_velocities
    from engine.cross_platform import compute_composite_score

    as_of_date = date.fromisoformat(as_of)
    start_date = as_of_date - timedelta(days=days)

    metrics = _safe_query(
        """
        SELECT source, metric_name, snapshot_date, metric_value
        FROM signal_snapshot
        WHERE topic_id = %s AND snapshot_date >= %s AND snapshot_date <= %s
        ORDER BY source, metric_name, snapshot_date
        """,
        [topic_id, start_date, as_of_date],
    )

    velocities = compute_all_velocities(topic_id, as_of_date)

    composite = compute_composite_score(topic_id, as_of_date)
    composite["score_date"] = str(composite["score_date"])

    return {"metrics": metrics, "velocities": velocities, "composite": composite}
