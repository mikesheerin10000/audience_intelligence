import json
import logging
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from config.scoring_weights import (
    BREADTH_BONUS_PER_SOURCE,
    CORROBORATION_WEIGHTS,
    KINDLE_AUTO_SURFACE_MIN_ORIGIN_SCORE,
    KINDLE_AUTO_SURFACE_SCORE_THRESHOLD,
    KINDLE_HIGH_MIN_CONFIRMING_SOURCES,
    STRONG_SIGNAL_BONUS,
    TRIAGE_THRESHOLDS,
)
from db.connection import execute_write

logger = logging.getLogger(__name__)
MATCH_CONFIDENCE_CUTOFF = 0.6
ORIGIN_SIGNAL_MAX_POINTS = {
    "tiktok_book": 20.0,
    "kindle": 12.0,
}
TIKTOK_HIGH_ORIGIN_SCORE_CUTOFF = 8.0
_ERROR_STATUSES = {
    "error",
    "empty",
    "rate_limited",
    "unavailable",
    "filtered_ambiguous",
    "filtered_low_confidence",
}

STRONG_THRESHOLDS = {
    "google_trends": lambda d: d.get("recent_avg", 0) >= 40,
    "serpapi_news": lambda d: (
        d.get("matched_results", 0) >= 3 and d.get("unique_sources", 0) >= 2
    ),
    "kindle": lambda d: (
        d.get("bsr_current", 0) > 0 and d.get("bsr_current", 0) <= 10000
    ),
    "reddit": lambda d: (
        d.get("recent_posts", 0) >= 10 and d.get("unique_subreddits", 0) >= 3
    ),
    "wikipedia": lambda d: d.get("avg_daily_views", 0) >= 1000,
    "tiktok": lambda d: (
        d.get("recent_posts", 0) >= 20 and d.get("total_views", 0) >= 50000
    ),
    "instagram": lambda d: (d.get("summary") or {}).get("sample_post_count", 0) >= 5,
}
PRIMARY_CONFIRMING_SOURCES = {
    "google_trends",
    "serpapi_news",
    "tiktok",
    "kindle",
}
SECONDARY_CONFIRMING_SOURCES = {"reddit", "wikipedia"}
ANNOUNCEMENT_DRIVEN_PENALTY = 8
NICHE_SIGNAL_PENALTY = 6


@dataclass
class TriageResult:
    score: float
    triage_status: str
    reasons: list = field(default_factory=list)
    source_scores: dict = field(default_factory=dict)


def _normalize_json_dict(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except Exception:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _has_positive_source_payload(payload):
    if not isinstance(payload, dict):
        return bool(payload)
    if not payload:
        return False
    status = str(payload.get("status") or "").strip().lower()
    if status == "matched" and set(payload.keys()) == {"status"}:
        return False
    if status in _ERROR_STATUSES:
        return False
    if payload.get("parse_failed"):
        return False
    return True


def _is_empty_or_error_payload(payload):
    if payload is None:
        return True
    if isinstance(payload, dict):
        if not payload:
            return True
        status = str(payload.get("status") or "").strip().lower()
        if status == "matched" and set(payload.keys()) == {"status"}:
            return True
        if status in _ERROR_STATUSES:
            return True
        if payload.get("parse_failed"):
            return True
    return False


def _merge_corroboration(prior, fresh):
    prior = prior if isinstance(prior, dict) else {}
    fresh = fresh if isinstance(fresh, dict) else {}

    merged = {}
    for source_key in set(prior) | set(fresh):
        prior_payload = prior.get(source_key)
        fresh_payload = fresh.get(source_key)

        if _has_positive_source_payload(fresh_payload):
            merged[source_key] = fresh_payload
            continue

        if _is_empty_or_error_payload(fresh_payload):
            if _has_positive_source_payload(prior_payload):
                merged[source_key] = prior_payload
            elif fresh_payload not in (None, {}):
                merged[source_key] = fresh_payload
            continue

        merged[source_key] = fresh_payload

    return merged


def _score_source(source_key, data):
    if not data or not isinstance(data, dict):
        return 0.0, None
    if not _passes_match_quality_gate(data):
        return 0.0, None

    max_points = CORROBORATION_WEIGHTS.get(source_key, 10)

    if source_key == "google_trends":
        avg = data.get("recent_avg", 0)
        if avg <= 0:
            return 0.0, None
        ratio = min(avg / 100.0, 1.0)
        pts = ratio * max_points
        return pts, f"Google Trends avg={avg:.0f}"

    if source_key == "wikipedia":
        views = data.get("avg_daily_views", 0)
        if views <= 0:
            return 0.0, None
        if views >= 1000:
            ratio = 1.0
        elif views >= 200:
            ratio = 0.6
        elif views >= 50:
            ratio = 0.3
        else:
            ratio = 0.1
        pts = ratio * max_points
        return pts, f"Wikipedia {views:.0f} views/day"

    if source_key == "serpapi_news":
        matched_results = data.get("matched_results", 0)
        unique_sources = data.get("unique_sources", 0)
        if matched_results <= 0:
            return 0.0, None
        result_ratio = min(matched_results / 5.0, 1.0)
        source_ratio = min(unique_sources / 4.0, 1.0)
        ratio = (result_ratio * 0.6) + (source_ratio * 0.4)
        pts = ratio * max_points
        return (
            pts,
            f"News {matched_results} matched articles across {unique_sources} outlets",
        )

    if source_key == "serpapi_organic":
        matched_results = data.get("matched_results", 0)
        unique_domains = data.get("unique_domains", 0)
        if matched_results <= 0:
            return 0.0, None
        result_ratio = min(matched_results / 5.0, 1.0)
        domain_ratio = min(unique_domains / 4.0, 1.0)
        ratio = (result_ratio * 0.5) + (domain_ratio * 0.3)
        best_position = data.get("best_position")
        if isinstance(best_position, int) and best_position > 0:
            ratio += 0.2 if best_position <= 3 else 0.1 if best_position <= 10 else 0.0
        # The weighted components intentionally sum to 1.0 at the maximum score.
        pts = min(ratio, 1.0) * max_points
        return (
            pts,
            f"Web search {matched_results} matched pages across {unique_domains} domains",
        )

    if source_key == "reddit":
        posts = data.get("recent_posts", 0)
        subs = data.get("unique_subreddits", 0)
        if posts <= 0:
            return 0.0, None
        post_ratio = min(posts / 25.0, 1.0)
        sub_ratio = min(subs / 5.0, 1.0)
        ratio = (post_ratio + sub_ratio) / 2
        pts = ratio * max_points
        return pts, f"Reddit {posts} posts across {subs} subreddits"

    if source_key == "kindle":
        current_bsr = data.get("bsr_current", 0)
        if current_bsr <= 0:
            return 0.0, None
        if current_bsr <= 1000:
            rank_ratio = 1.0
        elif current_bsr <= 5000:
            rank_ratio = 0.8
        elif current_bsr <= 20000:
            rank_ratio = 0.6
        elif current_bsr <= 100000:
            rank_ratio = 0.3
        else:
            rank_ratio = 0.1
        trend = str(data.get("trend") or "")
        trend_bonus = 0.15 if trend == "improving" else 0.0
        pts = min(rank_ratio + trend_bonus, 1.0) * max_points
        return pts, f"Kindle BSR #{current_bsr:,} ({trend or 'stable'})"

    if source_key == "tiktok":
        post_count = data.get("recent_posts", 0)
        views = data.get("total_views", 0)
        creators = data.get("unique_creators", 0)
        if post_count <= 0:
            return 0.0, None
        post_ratio = min(post_count / 50.0, 1.0)
        view_ratio = min(views / 500000.0, 1.0)
        creator_ratio = min(creators / 20.0, 1.0)
        ratio = (post_ratio + view_ratio + creator_ratio) / 3
        pts = ratio * max_points
        return pts, f"TikTok {post_count} posts, {views:,} views, {creators} creators"

    if source_key == "instagram":
        summary = data.get("summary") or {}
        posts = summary.get("sample_post_count", 0)
        likes = summary.get("total_likes", 0)
        creators = summary.get("unique_creators", 0)
        if posts <= 0 and likes <= 0:
            return 0.0, None
        post_ratio = min(posts / 15.0, 1.0)
        like_ratio = min(likes / 50000.0, 1.0)
        ratio = (post_ratio + like_ratio) / 2
        pts = ratio * max_points
        return pts, f"Instagram {posts} posts, {likes:,} likes"

    return 0.0, None


def _passes_match_quality_gate(data):
    if not data or not isinstance(data, dict):
        return False
    if data.get("ambiguous_match") is True:
        return False
    match_confidence = data.get("match_confidence")
    if match_confidence is None:
        return True
    try:
        return float(match_confidence) >= MATCH_CONFIDENCE_CUTOFF
    except (TypeError, ValueError):
        return False


def _as_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _has_broader_public_pull(corroboration):
    google_trends = _normalize_json_dict(corroboration.get("google_trends"))
    wikipedia = _normalize_json_dict(corroboration.get("wikipedia"))
    wikipedia_views = wikipedia.get("avg_daily_views", 0)
    if wikipedia_views >= 1000:
        return True

    tiktok = _normalize_json_dict(corroboration.get("tiktok"))
    has_tiktok_breakout = (
        tiktok.get("recent_posts", 0) >= 10
        and tiktok.get("unique_creators", 0) >= 5
        and tiktok.get("total_views", 0) >= 100000
    )
    if has_tiktok_breakout:
        return True

    instagram = _normalize_json_dict(corroboration.get("instagram"))
    summary = _normalize_json_dict(instagram.get("summary"))
    has_instagram_breakout = (
        summary.get("sample_post_count", 0) >= 5
        and summary.get("unique_creators", 0) >= 3
        and summary.get("total_likes", 0) >= 25000
    )
    if has_instagram_breakout:
        return True

    has_high_search_intent = google_trends.get("recent_avg", 0) >= 60
    if has_high_search_intent and wikipedia_views >= 200:
        return True

    if has_high_search_intent and (
        (
            tiktok.get("recent_posts", 0) >= 10
            and tiktok.get("unique_creators", 0) >= 5
            and tiktok.get("total_views", 0) >= 25000
        )
        or (
            summary.get("sample_post_count", 0) >= 5
            and summary.get("unique_creators", 0) >= 3
        )
    ):
        return True

    return False


def _apply_signal_penalties(corroboration, spike_source, source_scores, reasons):
    penalty = 0
    broader_public_pull = _has_broader_public_pull(corroboration)

    has_press_signal = any(
        source_scores.get(source_key, 0) > 0
        for source_key in ("serpapi_news", "serpapi_organic")
    )
    if has_press_signal and not broader_public_pull:
        penalty += ANNOUNCEMENT_DRIVEN_PENALTY
        reasons.append(
            "announcement-driven coverage without broader public pull "
            f"(-{ANNOUNCEMENT_DRIVEN_PENALTY})"
        )

    has_reader_core_signal = any(
        source_scores.get(source_key, 0) > 0 for source_key in ("reddit", "kindle")
    )
    if (
        spike_source in {"kindle", "tiktok_book"}
        and has_reader_core_signal
        and (
            source_scores.get("kindle", 0) > 0
            or source_scores.get("origin_signal", 0) > 0
        )
        and not broader_public_pull
    ):
        penalty += NICHE_SIGNAL_PENALTY
        reasons.append(
            "reader-core signal remains niche without broader public pull "
            f"(-{NICHE_SIGNAL_PENALTY})"
        )

    return penalty, broader_public_pull


def _score_origin_signal(spike_source, origin):
    if not origin or not isinstance(origin, dict):
        return 0.0, None

    max_points = ORIGIN_SIGNAL_MAX_POINTS.get(spike_source)
    if not max_points:
        return 0.0, None

    improvement = max(_as_float(origin.get("improvement")), 0.0)
    avg_7d = max(
        _as_float(origin.get("avg_7d"), _as_float(origin.get("current_value"))), 0.0
    )
    details = origin.get("details") or {}
    velocity_ratio = max(_as_float(details.get("velocity_ratio"), 1.0), 1.0)
    spike_metric = str(origin.get("spike_metric") or "")

    if spike_source == "tiktok_book":
        if avg_7d <= 0 or improvement <= 0:
            return 0.0, None

        improvement_ratio = min(improvement / 2.5, 1.0)
        if spike_metric == "total_views":
            volume_ratio = min(avg_7d / 100000.0, 1.0)
        else:
            volume_ratio = min(avg_7d / 15.0, 1.0)
        velocity_component = min(max((velocity_ratio - 1.0) / 3.0, 0.0), 1.0)
        ratio = (
            (improvement_ratio * 0.5)
            + (volume_ratio * 0.3)
            + (velocity_component * 0.2)
        )
        pts = round(ratio * max_points, 1)
        if pts <= 0:
            return 0.0, None
        return (
            pts,
            f"origin TikTok spike: {spike_metric or 'activity'} "
            f"+{improvement * 100:.0f}%, avg_7d={avg_7d:.1f}, velocity={velocity_ratio:.2f}x",
        )

    if spike_source == "kindle":
        if improvement <= 0:
            return 0.0, None

        current_value = max(_as_float(origin.get("current_value")), 0.0)
        improvement_ratio = min(improvement / 0.8, 1.0)
        if current_value <= 1000:
            rank_ratio = 1.0
        elif current_value <= 5000:
            rank_ratio = 0.8
        elif current_value <= 20000:
            rank_ratio = 0.6
        elif current_value <= 100000:
            rank_ratio = 0.3
        else:
            rank_ratio = 0.1
        pts = round(((improvement_ratio * 0.6) + (rank_ratio * 0.4)) * max_points, 1)
        if pts <= 0:
            return 0.0, None
        return (
            pts,
            f"origin Kindle spike: bsr={current_value:.0f}, improvement=+{improvement * 100:.0f}%",
        )

    return 0.0, None


def score_corroboration(corroboration, spike_source, origin=None):
    if not corroboration or not isinstance(corroboration, dict):
        return TriageResult(
            score=0, triage_status="noise", reasons=["no corroboration data"]
        )

    source_scores = {}
    reasons = []
    primary_confirming_sources = 0
    secondary_confirming_sources = 0

    for source_key in CORROBORATION_WEIGHTS:
        data = corroboration.get(source_key)
        pts, reason = _score_source(source_key, data)
        if pts > 0:
            source_scores[source_key] = round(pts, 1)
            reasons.append(reason)
            if source_key != spike_source:
                if source_key in PRIMARY_CONFIRMING_SOURCES:
                    primary_confirming_sources += 1
                elif source_key in SECONDARY_CONFIRMING_SOURCES:
                    secondary_confirming_sources += 1

    base_score = sum(source_scores.values())
    origin_score = 0.0
    origin_reason = None
    if corroboration:
        origin_score, origin_reason = _score_origin_signal(spike_source, origin)
        if origin_score > 0:
            source_scores["origin_signal"] = round(origin_score, 1)
            reasons.append(origin_reason)

    breadth_bonus = 0
    confirming_sources = primary_confirming_sources + secondary_confirming_sources
    if confirming_sources > 0:
        breadth_bonus = (
            max(0, primary_confirming_sources - 1) * BREADTH_BONUS_PER_SOURCE
        )
        if primary_confirming_sources > 0:
            breadth_bonus += secondary_confirming_sources * 2
        if breadth_bonus > 0:
            reasons.append(
                "breadth: "
                f"{primary_confirming_sources} primary + "
                f"{secondary_confirming_sources} secondary confirming sources "
                f"(+{breadth_bonus})"
            )

    strong_bonus = 0
    for source_key, check_fn in STRONG_THRESHOLDS.items():
        data = corroboration.get(source_key)
        if (
            source_key != spike_source
            and source_key in PRIMARY_CONFIRMING_SOURCES
            and _passes_match_quality_gate(data)
            and check_fn(data)
        ):
            strong_bonus = STRONG_SIGNAL_BONUS
            reasons.append(f"strong signal from {source_key} (+{STRONG_SIGNAL_BONUS})")
            break

    penalty, broader_public_pull = _apply_signal_penalties(
        corroboration, spike_source, source_scores, reasons
    )

    total = base_score + origin_score + breadth_bonus + strong_bonus - penalty
    total = max(total, 0.0)
    total = min(total, 100.0)

    if total >= TRIAGE_THRESHOLDS["high"]:
        status = "high"
    elif total >= TRIAGE_THRESHOLDS["medium"]:
        status = "medium"
    else:
        status = "noise"

    if (
        spike_source == "kindle"
        and status == "high"
        and confirming_sources < KINDLE_HIGH_MIN_CONFIRMING_SOURCES
    ):
        status = "medium"
        reasons.append(
            "Kindle high withheld: requires at least "
            f"{KINDLE_HIGH_MIN_CONFIRMING_SOURCES} confirming sources"
        )

    if (
        spike_source == "tiktok_book"
        and status == "high"
        and origin_score < TIKTOK_HIGH_ORIGIN_SCORE_CUTOFF
    ):
        status = "medium"
        reasons.append(
            "high alert withheld: originating TikTok spike is not yet strong enough"
        )

    if status == "high" and not broader_public_pull:
        status = "medium"
        reasons.append(
            "high alert withheld: needs broader public pull beyond press or reader-core activity"
        )

    return TriageResult(
        score=round(total, 1),
        triage_status=status,
        reasons=reasons,
        source_scores=source_scores,
    )


def _build_origin_payload(row):
    details = _normalize_json_dict(row.get("details"))
    return {
        "spike_metric": row.get("spike_metric"),
        "current_value": row.get("current_value"),
        "avg_7d": row.get("avg_7d"),
        "avg_30d": row.get("avg_30d"),
        "improvement": row.get("improvement"),
        "details": details if isinstance(details, dict) else {},
    }


def _score_row_for_triage(row, corroboration):
    return score_corroboration(
        corroboration,
        row.get("source"),
        origin=_build_origin_payload(row),
    )


def should_auto_surface(result, spike_source, origin, details_payload):
    if spike_source != "kindle":
        return False
    if not result or result.triage_status != "medium":
        return False
    # Keep this as a narrow medium-band fallback for unusually strong Kindle
    # spikes that still missed the stricter multi-confirmation high gate.
    details = _normalize_json_dict(details_payload)
    if details.get("is_likely_promo"):
        return False
    if result.score < KINDLE_AUTO_SURFACE_SCORE_THRESHOLD:
        return False
    origin_score, _ = _score_origin_signal("kindle", origin)
    if origin_score < KINDLE_AUTO_SURFACE_MIN_ORIGIN_SCORE:
        return False
    confirming_sources = [
        name
        for name, points in (result.source_scores or {}).items()
        if name not in {"kindle", "origin_signal"} and points > 0
    ]
    return bool(confirming_sources)


def _load_corroborate_spike():
    fn = globals().get("corroborate_spike")
    if callable(fn):
        return fn
    from engine.corroboration import corroborate_spike as _corroborate_spike

    globals()["corroborate_spike"] = _corroborate_spike
    return _corroborate_spike


def _load_tiktok_book_corroboration():
    fn = globals().get("run_tiktok_book_corroboration")
    if callable(fn):
        return fn
    from engine.tiktok_book_detector import (
        run_tiktok_book_corroboration as _run_tiktok_book_corroboration,
    )

    globals()["run_tiktok_book_corroboration"] = _run_tiktok_book_corroboration
    return _run_tiktok_book_corroboration


def _recorroborate_alert(row):
    source = row.get("source")
    # Rescue live refresh re-runs the automatic corroboration policy. Manual/detail
    # flows are the only places that opt back into Instagram explicitly.
    if source == "kindle":
        source_ref = _normalize_json_dict(row.get("source_ref"))
        corroborate_spike = _load_corroborate_spike()
        return (
            corroborate_spike(
                source_ref.get("asin"),
                row.get("subject_title"),
                row.get("subject_author"),
            )
            or {}
        )

    if source == "tiktok_book":
        run_tiktok_book_corroboration = _load_tiktok_book_corroboration()
        payload = (
            run_tiktok_book_corroboration(
                row.get("subject_title"),
                row.get("subject_author"),
            )
            or {}
        )

        if not isinstance(payload, dict):
            return {}

        if "corroboration" not in payload and "source_statuses" not in payload:
            return payload

        merged = _normalize_json_dict(payload.get("corroboration"))
        source_statuses = _normalize_json_dict(payload.get("source_statuses"))
        for source_key, status_payload in source_statuses.items():
            status_payload = _normalize_json_dict(status_payload)
            status = str(status_payload.get("status") or "").strip().lower()
            if status and source_key not in merged:
                merged[source_key] = {"status": status}
        return merged

    return {}


def triage_alert(
    alert_id,
    corroboration,
    spike_source,
    origin=None,
    send_notifications=True,
    persist_corroboration=None,
):
    result = score_corroboration(corroboration, spike_source, origin=origin)
    now = datetime.now(timezone.utc)

    from db.connection import execute_query

    prior = execute_query(
        "SELECT triage_status, status FROM discovery_alert WHERE id = %s",
        (alert_id,),
    )
    prior_status = prior[0].get("triage_status") if prior else None
    prior_alert_status = prior[0].get("status") if prior else None
    if prior_alert_status is None:
        prior_alert_status = "new"
    alert_was_new = prior_alert_status == "new"

    if persist_corroboration is not None:
        execute_write(
            """
            UPDATE discovery_alert
            SET corroboration = %s::jsonb,
                corroboration_score = %s,
                triage_status = %s,
                triage_reasons = %s::jsonb,
                triage_source_scores = %s::jsonb,
                triaged_at = %s,
                updated_at = NOW()
            WHERE id = %s
            """,
            (
                json.dumps(persist_corroboration),
                result.score,
                result.triage_status,
                json.dumps(result.reasons),
                json.dumps(result.source_scores),
                now,
                alert_id,
            ),
        )
    else:
        execute_write(
            """
            UPDATE discovery_alert
            SET corroboration_score = %s,
                triage_status = %s,
                triage_reasons = %s::jsonb,
                triage_source_scores = %s::jsonb,
                triaged_at = %s,
                updated_at = NOW()
            WHERE id = %s
            """,
            (
                result.score,
                result.triage_status,
                json.dumps(result.reasons),
                json.dumps(result.source_scores),
                now,
                alert_id,
            ),
        )
    logger.info(
        "Triaged alert %s: score=%.1f status=%s reasons=%s",
        alert_id,
        result.score,
        result.triage_status,
        result.reasons,
    )

    auto_surfaceable = should_auto_surface(
        result, spike_source, origin, (origin or {}).get("details")
    )
    newly_auto_surfaceable = auto_surfaceable and alert_was_new
    newly_high = (
        alert_was_new and result.triage_status == "high" and prior_status != "high"
    )
    if newly_high or newly_auto_surfaceable:
        try:
            from engine.promoter import auto_promote_alert

            auto_promote_alert(alert_id)
        except Exception as e:
            logger.warning("Auto-promote failed for alert %s: %s", alert_id, e)
        if send_notifications:
            try:
                _notify_single_alert(alert_id)
            except Exception as e:
                logger.warning(
                    "Immediate notification failed for alert %s: %s", alert_id, e
                )

    return result


def _resolve_notification_targets():
    webhook = os.getenv("SLACK_WEBHOOK_URL", "").strip()

    cfg = {}
    try:
        from api.routes.digest import _get_config

        cfg = _get_config() or {}
    except Exception:
        cfg = {}

    if not webhook:
        webhook = str(cfg.get("slack_webhook_url") or "").strip()

    return {"webhook": webhook}


def _list_alert_email_targets():
    from api.auth import service as auth_service

    try:
        return auth_service.list_alert_email_recipients()
    except Exception as e:
        logger.warning("Alert recipient lookup failed: %s", e)
        return []


def _notify_single_alert(alert_id):
    from db.connection import execute_query

    rows = execute_query(
        """
        SELECT id, source, subject_title, subject_author,
               corroboration_score, triage_reasons, improvement,
               corroboration
        FROM discovery_alert
        WHERE id = %s
        """,
        (alert_id,),
    )
    if not rows:
        return {"notified": 0, "slack_sent": False, "email_sent": False}

    alerts = [dict(rows[0])]
    text = _build_notification_text(alerts)

    from api.routes.digest import send_email_digest, send_slack_digest

    targets = _resolve_notification_targets()
    results = {"notified": len(alerts), "slack_sent": False, "email_sent": False}

    if targets.get("webhook"):
        try:
            results["slack_sent"] = send_slack_digest(targets["webhook"], text)
        except Exception as e:
            logger.warning("Slack notification failed: %s", e)

    email_targets = _list_alert_email_targets()
    if email_targets:
        title = alerts[0].get("subject_title") or "discovery alert"
        for email_to in email_targets:
            try:
                sent = send_email_digest(
                    email_to,
                    f"[Alert] High-confidence spike -- {title} -- {date.today()}",
                    f"<pre>{text}</pre>",
                    text,
                )
                results["email_sent"] = results["email_sent"] or bool(sent)
            except Exception as e:
                logger.warning("Email notification failed for %s: %s", email_to, e)

    return results


def triage_pending_alerts(days_back=30):
    from db.connection import execute_query

    # This path only re-scores stored corroboration payloads; it does not
    # re-fetch provider data.
    rows = execute_query(
        """
        SELECT id, source, corroboration, spike_metric, current_value,
               avg_7d, avg_30d, improvement, details
        FROM discovery_alert
        WHERE (triage_status IS NULL OR triage_status = 'pending')
          AND detected_date >= CURRENT_DATE - %s
        ORDER BY detected_date DESC
        """,
        (days_back,),
    )

    triaged = {"high": 0, "medium": 0, "noise": 0}
    for row in rows:
        corr = row["corroboration"] or {}
        if isinstance(corr, str):
            corr = json.loads(corr)
        details = row.get("details") or {}
        if isinstance(details, str):
            details = json.loads(details)
        origin = {
            "spike_metric": row.get("spike_metric"),
            "current_value": row.get("current_value"),
            "avg_7d": row.get("avg_7d"),
            "avg_30d": row.get("avg_30d"),
            "improvement": row.get("improvement"),
            "details": details if isinstance(details, dict) else {},
        }
        result = triage_alert(row["id"], corr, row["source"], origin=origin)
        triaged[result.triage_status] = triaged.get(result.triage_status, 0) + 1

    logger.info("Triaged %d pending alerts: %s", len(rows), triaged)
    return triaged


def rescue_recent_alerts(
    days_back=90,
    statuses=("pending", "medium", "noise"),
    dry_run=False,
    send_notifications=True,
    refresh_corroboration=False,
):
    from db.connection import execute_query

    status_list = [s for s in statuses if s]
    if not status_list:
        return {
            "scanned": 0,
            "rescued": 0,
            "would_change": 0,
            "newly_high": 0,
            "failed": 0,
            "notifications_sent": 0,
        }

    status_placeholders = ", ".join(["%s"] * len(status_list))
    rows = execute_query(
        f"""
        SELECT id, source, source_ref, subject_title, subject_author,
               corroboration, triage_status, spike_metric, current_value,
               avg_7d, avg_30d, improvement, details
        FROM discovery_alert
        WHERE source IN ('kindle', 'tiktok_book')
          AND COALESCE(triage_status, 'pending') IN ({status_placeholders})
          AND detected_date >= CURRENT_DATE - %s
        ORDER BY detected_date DESC, id DESC
        """,
        [*status_list, days_back],
    )

    summary = {
        "scanned": 0,
        "rescued": 0,
        "would_change": 0,
        "newly_high": 0,
        "failed": 0,
        "notifications_sent": 0,
    }

    for raw_row in rows:
        row = dict(raw_row)
        summary["scanned"] += 1

        try:
            prior_stored_status = row.get("triage_status") or "pending"
            prior_corroboration = _normalize_json_dict(row.get("corroboration"))
            prior_result = _score_row_for_triage(row, prior_corroboration)
            prior_computed_status = prior_result.triage_status
            merged_corroboration = prior_corroboration
            if refresh_corroboration:
                fresh_corroboration = _normalize_json_dict(_recorroborate_alert(row))
                merged_corroboration = _merge_corroboration(
                    prior_corroboration,
                    fresh_corroboration,
                )
            new_result = _score_row_for_triage(row, merged_corroboration)
            new_computed_status = new_result.triage_status

            if new_computed_status != prior_computed_status:
                summary["would_change"] += 1

            became_high = (
                new_computed_status == "high" and prior_computed_status != "high"
            )
            if became_high:
                summary["newly_high"] += 1

            if dry_run:
                continue

            origin = _build_origin_payload(row)
            persist_corroboration = None
            if merged_corroboration != prior_corroboration:
                persist_corroboration = merged_corroboration
            result = triage_alert(
                row["id"],
                merged_corroboration,
                row["source"],
                origin=origin,
                send_notifications=send_notifications,
                persist_corroboration=persist_corroboration,
            )

            if (
                merged_corroboration != prior_corroboration
                or result.triage_status != prior_computed_status
            ):
                summary["rescued"] += 1
            if (
                send_notifications
                and result.triage_status == "high"
                and prior_stored_status != "high"
            ):
                summary["notifications_sent"] += 1
        except Exception:
            summary["failed"] += 1
            logger.exception("Alert rescue failed for id=%s", row.get("id"))

    logger.info(
        "Rescue summary days_back=%s statuses=%s dry_run=%s send_notifications=%s refresh_corroboration=%s -> %s",
        days_back,
        status_list,
        dry_run,
        send_notifications,
        refresh_corroboration,
        summary,
    )
    return summary


def notify_high_alerts(days_back=1):
    from db.connection import execute_query

    rows = execute_query(
        """
        SELECT id, source, subject_title, subject_author,
               corroboration_score, triage_reasons, improvement
        FROM discovery_alert
        WHERE triage_status = 'high'
          AND detected_date >= CURRENT_DATE - %s
        ORDER BY corroboration_score DESC
        """,
        (days_back,),
    )
    if not rows:
        logger.info("No high-confidence alerts to notify")
        return {"notified": 0}

    alerts = [dict(r) for r in rows]
    text = _build_notification_text(alerts)

    from api.routes.digest import send_email_digest, send_slack_digest

    results = {"notified": len(alerts), "slack_sent": False, "email_sent": False}

    targets = _resolve_notification_targets()
    webhook = targets.get("webhook", "")

    if webhook:
        try:
            results["slack_sent"] = send_slack_digest(webhook, text)
        except Exception as e:
            logger.warning("Slack notification failed: %s", e)

    email_targets = _list_alert_email_targets()
    if email_targets:
        for email_to in email_targets:
            try:
                sent = send_email_digest(
                    email_to,
                    f"[Alert] {len(alerts)} high-confidence spike(s) -- {date.today()}",
                    f"<pre>{text}</pre>",
                    text,
                )
                results["email_sent"] = results["email_sent"] or bool(sent)
            except Exception as e:
                logger.warning("Email notification failed for %s: %s", email_to, e)

    logger.info("Notification results: %s", results)
    return results


def _build_notification_text(alerts):
    lines = [
        f"HIGH-CONFIDENCE ALERTS ({len(alerts)})",
        "=" * 50,
        "",
    ]
    for a in alerts:
        score = a.get("corroboration_score", 0)
        imp = a.get("improvement")
        imp_str = f" (+{float(imp) * 100:.0f}%)" if imp else ""
        author = f" by {a['subject_author']}" if a.get("subject_author") else ""
        lines.append(f"  [{a['source']}] {a['subject_title']}{author}{imp_str}")
        lines.append(f"    Corroboration score: {score:.0f}/100")

        reasons = a.get("triage_reasons") or []
        if isinstance(reasons, str):
            reasons = json.loads(reasons)
        for r in reasons[:3]:
            lines.append(f"    - {r}")

        corr = a.get("corroboration") or {}
        if isinstance(corr, str):
            corr = json.loads(corr)
        ai_digest = corr.get("ai_digest") or {}
        if ai_digest.get("summary"):
            lines.append("")
            lines.append(f"    AI Brief: {ai_digest['summary']}")
        lines.append("")

    lines.append("Review: check the Alerts dashboard for full details.")
    return "\n".join(lines)


if __name__ == "__main__":
    import argparse
    import sys

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--score-pending", action="store_true", help="Triage all pending alerts"
    )
    parser.add_argument(
        "--notify",
        action="store_true",
        help="Send notifications for high-confidence alerts",
    )
    parser.add_argument(
        "--rescue",
        action="store_true",
        help="Re-triage recent alerts (optional live corroboration refresh)",
    )
    parser.add_argument("--days-back", type=int, default=7)
    parser.add_argument(
        "--statuses",
        nargs="+",
        default=["pending", "medium", "noise"],
        help="Statuses to include in rescue mode",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run rescue without writes or notifications",
    )
    parser.add_argument(
        "--no-send-notifications",
        action="store_true",
        help="Disable immediate notifications in live rescue mode",
    )
    parser.add_argument(
        "--refresh-corroboration",
        action="store_true",
        help="Refresh live corroboration before rescue scoring",
    )
    args = parser.parse_args()

    if args.score_pending:
        result = triage_pending_alerts(days_back=args.days_back)
        print(json.dumps(result, indent=2))
    elif args.rescue:
        result = rescue_recent_alerts(
            days_back=args.days_back,
            statuses=tuple(args.statuses),
            dry_run=args.dry_run,
            send_notifications=not args.no_send_notifications,
            refresh_corroboration=args.refresh_corroboration,
        )
        print(json.dumps(result, indent=2))
    elif args.notify:
        result = notify_high_alerts(days_back=args.days_back)
        print(json.dumps(result, indent=2))
    else:
        parser.print_help()
        sys.exit(1)
