import logging
from datetime import date, timedelta
from typing import Any, Optional

from config.scoring_weights import ABSOLUTE_THRESHOLDS
from db.connection import execute_query

logger = logging.getLogger(__name__)

METRIC_SOURCE_MAP = {
    "google_trends": [
        "interest_over_time",
        "interest_7d_avg",
        "related_rising_count",
        "breakout_flag",
    ],
    "kindle": [
        "top10_churn_rate",
        "top_bsr_improvement",
        "ku_percentage_top20",
        "review_velocity",
        "rising_author_count",
    ],
    "reddit": [
        "subscriber_count",
        "subscriber_growth_7d",
        "active_users",
        "posts_per_day_avg",
        "comments_per_post_avg",
        "community_count",
    ],
    "tiktok": [
        "hashtag_interest",
    ],
}

SCORING_HISTORY_DAYS = 90
SCORING_PROGRESS_INTERVAL = 100


def get_metric_history(
    topic_id: int,
    source: str,
    metric_name: str,
    days: int = 90,
    as_of_date: date = None,
) -> list[float]:
    if as_of_date is None:
        as_of_date = date.today()
    cutoff_date = as_of_date - timedelta(days=days)
    query = """
        SELECT metric_value
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = %s
          AND metric_name = %s
          AND snapshot_date <= %s
          AND snapshot_date >= %s
        ORDER BY snapshot_date ASC
    """
    rows = execute_query(
        query, (topic_id, source, metric_name, as_of_date, cutoff_date)
    )
    return [float(r["metric_value"]) for r in rows if r["metric_value"] is not None]


def _all_scoring_metric_names() -> list[str]:
    return sorted(
        {
            metric_name
            for metrics in METRIC_SOURCE_MAP.values()
            for metric_name in metrics
        }
    )


def _load_metric_history_index(
    topic_ids: list[int],
    as_of_date: date,
    days: int = SCORING_HISTORY_DAYS,
) -> dict[int, dict[str, dict[str, list[dict[str, Any]]]]]:
    if not topic_ids:
        return {}
    cutoff_date = as_of_date - timedelta(days=days)

    rows = execute_query(
        """
        SELECT topic_id, source, metric_name, metric_value, metadata, snapshot_date
        FROM signal_snapshot
        WHERE topic_id = ANY(%s)
          AND source = ANY(%s)
          AND metric_name = ANY(%s)
          AND snapshot_date <= %s
          AND snapshot_date >= %s
        ORDER BY topic_id, source, metric_name, snapshot_date ASC
        """,
        (
            topic_ids,
            list(METRIC_SOURCE_MAP.keys()),
            _all_scoring_metric_names(),
            as_of_date,
            cutoff_date,
        ),
    )

    index: dict[int, dict[str, dict[str, list[dict[str, Any]]]]] = {}
    for row in rows:
        topic_id = int(row["topic_id"])
        source = str(row["source"])
        metric_name = str(row["metric_name"])
        source_metrics = index.setdefault(topic_id, {}).setdefault(source, {})
        source_metrics.setdefault(metric_name, []).append(dict(row))
    return index


def _get_metric_history_from_index(
    history_index: dict[int, dict[str, dict[str, list[dict[str, Any]]]]],
    topic_id: int,
    source: str,
    metric_name: str,
) -> list[float]:
    rows = history_index.get(topic_id, {}).get(source, {}).get(metric_name, [])
    return [
        float(row["metric_value"])
        for row in rows
        if row.get("metric_value") is not None
    ]


def _check_breakout_from_index(
    history_index: dict[int, dict[str, dict[str, list[dict[str, Any]]]]],
    topic_id: int,
    source: str,
    as_of_date: date,
) -> bool:
    rows = history_index.get(topic_id, {}).get(source, {}).get("breakout_flag", [])
    for row in rows:
        snapshot_date = row.get("snapshot_date")
        if isinstance(snapshot_date, str):
            try:
                snapshot_date = date.fromisoformat(snapshot_date)
            except ValueError:
                continue
        if snapshot_date != as_of_date:
            continue
        metric_value = row.get("metric_value")
        if metric_value is not None and float(metric_value) >= 1:
            return True
        metadata = row.get("metadata") or {}
        if isinstance(metadata, dict) and metadata.get("growth_label") == "Breakout":
            return True
    return False


def _check_breakout(topic_id: int, source: str, as_of_date: date) -> bool:
    query = """
        SELECT metric_value, metadata
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = %s
          AND metric_name = 'breakout_flag'
          AND snapshot_date = %s
    """
    rows = execute_query(query, (topic_id, source, as_of_date))
    if not rows:
        return False
    row = rows[0]
    if row["metric_value"] is not None and float(row["metric_value"]) >= 1:
        return True
    metadata = row.get("metadata") or {}
    if isinstance(metadata, dict) and metadata.get("growth_label") == "Breakout":
        return True
    return False


def _mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def compute_velocity(
    topic_id: int,
    source: str,
    metric_name: str,
    as_of_date: date,
    history_index: dict[int, dict[str, dict[str, list[dict[str, Any]]]]] | None = None,
    breakout_override: bool | None = None,
) -> Optional[float]:
    breakout = (
        breakout_override
        if breakout_override is not None
        else (
            _check_breakout_from_index(history_index, topic_id, source, as_of_date)
            if history_index is not None
            else _check_breakout(topic_id, source, as_of_date)
        )
    )

    if source == "google_trends" and breakout:
        logger.info(
            "Google Trends Breakout detected for topic_id=%s, metric=%s, auto-scoring 95+",
            topic_id,
            metric_name,
        )
        history = (
            _get_metric_history_from_index(history_index, topic_id, source, metric_name)
            if history_index is not None
            else get_metric_history(
                topic_id,
                source,
                metric_name,
                days=SCORING_HISTORY_DAYS,
                as_of_date=as_of_date,
            )
        )
        bonus = min(5.0, len(history) * 0.5)
        return min(100.0, 95.0 + bonus)

    history = (
        _get_metric_history_from_index(history_index, topic_id, source, metric_name)
        if history_index is not None
        else get_metric_history(
            topic_id,
            source,
            metric_name,
            days=SCORING_HISTORY_DAYS,
            as_of_date=as_of_date,
        )
    )

    if len(history) < 7:
        if not history:
            return None
        threshold = ABSOLUTE_THRESHOLDS.get(metric_name)
        if threshold is None or threshold == 0:
            return None
        current = history[-1]
        ratio = current / threshold
        score = min(50.0, ratio * 25.0)
        score = round(max(0.0, score), 1)
        logger.debug(
            "Bootstrap scoring for topic_id=%s %s/%s: current=%.2f threshold=%.2f score=%.1f (%d points)",
            topic_id,
            source,
            metric_name,
            current,
            threshold,
            score,
            len(history),
        )
        return score

    current = history[-1]
    avg_7d = _mean(history[-7:])
    avg_30d = _mean(history[-30:]) if len(history) >= 30 else _mean(history)
    avg_90d = _mean(history)

    if avg_30d == 0:
        threshold = ABSOLUTE_THRESHOLDS.get(metric_name)
        if threshold is None or threshold == 0:
            logger.debug(
                "No absolute threshold for metric=%s with zero baseline, scoring 0",
                metric_name,
            )
            return 0.0
        ratio = current / threshold
        score = min(100.0, ratio * 50.0)
        logger.debug(
            "Absolute threshold scoring for %s: current=%.2f threshold=%.2f score=%.1f",
            metric_name,
            current,
            threshold,
            score,
        )
        return round(score, 1)

    ratio_7d_vs_30d = avg_7d / avg_30d if avg_30d > 0 else 1.0
    ratio_7d_vs_90d = avg_7d / avg_90d if avg_90d > 0 else 1.0

    growth_raw = max(ratio_7d_vs_30d, ratio_7d_vs_90d)
    if growth_raw <= 1.0:
        growth_score = max(0.0, (growth_raw - 0.5) * 20.0)
    elif growth_raw <= 1.5:
        growth_score = 10.0 + (growth_raw - 1.0) * 40.0
    elif growth_raw <= 2.0:
        growth_score = 30.0 + (growth_raw - 1.5) * 20.0
    else:
        growth_score = 40.0 + min(10.0, (growth_raw - 2.0) * 5.0)
    growth_score = min(50.0, max(0.0, growth_score))

    accel_score = 0.0
    if len(history) >= 14:
        recent_7d = _mean(history[-7:])
        prior_7d = _mean(history[-14:-7])
        if prior_7d > 0:
            acceleration = (recent_7d - prior_7d) / prior_7d
        else:
            acceleration = 0.0 if recent_7d == 0 else 1.0

        if acceleration <= 0:
            accel_score = 0.0
        elif acceleration <= 0.5:
            accel_score = acceleration * 30.0
        elif acceleration <= 1.0:
            accel_score = 15.0 + (acceleration - 0.5) * 20.0
        else:
            accel_score = 25.0 + min(5.0, (acceleration - 1.0) * 5.0)
        accel_score = min(30.0, max(0.0, accel_score))

    spike_bonus = 0.0
    if current > 0 and avg_30d > 0:
        spike_ratio = current / avg_30d
        if spike_ratio >= 3.0:
            spike_bonus = 20.0
            logger.info(
                "Spike detected for topic_id=%s %s/%s: current=%.2f avg_30d=%.2f (%.0f%%)",
                topic_id,
                source,
                metric_name,
                current,
                avg_30d,
                spike_ratio * 100,
            )

    total = growth_score + accel_score + spike_bonus
    total = min(100.0, max(0.0, total))
    total = round(total, 1)

    logger.debug(
        "Velocity for topic_id=%s %s/%s: growth=%.1f accel=%.1f spike=%.1f total=%.1f "
        "[ratios: 7v30=%.2f 7v90=%.2f current=%.2f avg_7d=%.2f avg_30d=%.2f avg_90d=%.2f]",
        topic_id,
        source,
        metric_name,
        growth_score,
        accel_score,
        spike_bonus,
        total,
        ratio_7d_vs_30d,
        ratio_7d_vs_90d,
        current,
        avg_7d,
        avg_30d,
        avg_90d,
    )

    return total


def compute_all_velocities(
    topic_id: int,
    as_of_date: date,
    history_index: dict[int, dict[str, dict[str, list[dict[str, Any]]]]] | None = None,
) -> dict:
    results = {}

    for source, metrics in METRIC_SOURCE_MAP.items():
        breakout = (
            _check_breakout_from_index(history_index, topic_id, source, as_of_date)
            if history_index is not None and source == "google_trends"
            else None
        )
        source_velocities = {}
        for metric_name in metrics:
            velocity = compute_velocity(
                topic_id,
                source,
                metric_name,
                as_of_date,
                history_index=history_index,
                breakout_override=breakout,
            )
            if velocity is not None:
                source_velocities[metric_name] = velocity

        if source_velocities:
            values = list(source_velocities.values())
            source_velocities["_avg"] = round(_mean(values), 1)
            source_velocities["_max"] = round(max(values), 1)
            source_velocities["_count"] = len(values)
            results[source] = source_velocities

    logger.info(
        "Computed velocities for topic_id=%s as_of=%s: %d sources active",
        topic_id,
        as_of_date,
        len(results),
    )

    return results


def compute_all_velocities_for_topics(
    topic_ids: list[int], as_of_date: date
) -> dict[int, dict]:
    history_index = _load_metric_history_index(topic_ids, as_of_date)
    return {
        topic_id: compute_all_velocities(
            topic_id, as_of_date, history_index=history_index
        )
        for topic_id in topic_ids
    }
