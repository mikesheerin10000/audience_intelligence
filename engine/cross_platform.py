import logging
from datetime import date, timedelta
from typing import Callable

from config.scoring_weights import BREADTH_MULTIPLIERS, SIGNAL_THRESHOLD, SOURCE_WEIGHTS
from db.connection import execute_query, execute_write
from engine.spike_detector import (
    SCORING_PROGRESS_INTERVAL,
    compute_all_velocities,
    compute_all_velocities_for_topics,
)

logger = logging.getLogger(__name__)

SOURCE_VELOCITY_COLUMN = {
    "google_trends": "google_trends_velocity",
    "reddit": "reddit_velocity",
    "kindle": "kindle_velocity",
    "tiktok": "tiktok_velocity",
}


SCORING_SAVE_BATCH_SIZE = 200


def has_existing_adaptation(topic_id, adaptation_topic_ids=None):
    if adaptation_topic_ids is not None:
        return topic_id in adaptation_topic_ids
    rows = execute_query(
        "SELECT 1 FROM adaptation_signal WHERE topic_id = %s LIMIT 1",
        (topic_id,),
    )
    return len(rows) > 0


def compute_composite_score(
    topic_id,
    score_date,
    all_velocities=None,
    has_adaptation=None,
):
    if all_velocities is None:
        all_velocities = compute_all_velocities(topic_id, score_date)

    velocities_by_source = {}
    for source in SOURCE_WEIGHTS:
        source_data = all_velocities.get(source)
        if source_data:
            velocities_by_source[source] = source_data.get("_max", 0.0)
        else:
            velocities_by_source[source] = 0.0

    platform_count = sum(
        1 for v in velocities_by_source.values() if v > SIGNAL_THRESHOLD
    )

    weighted_sum = sum(
        velocities_by_source[src] * weight for src, weight in SOURCE_WEIGHTS.items()
    )
    total_weight = sum(SOURCE_WEIGHTS.values())
    normalized = (weighted_sum / total_weight) if total_weight > 0 else 0.0
    normalized = min(normalized, 100.0)

    breadth_multiplier = BREADTH_MULTIPLIERS.get(
        platform_count, max(BREADTH_MULTIPLIERS.values())
    )
    breadth_score = normalized * breadth_multiplier / max(BREADTH_MULTIPLIERS.values())

    composite = breadth_score

    if has_adaptation is None:
        has_adaptation = has_existing_adaptation(topic_id)

    if has_adaptation:
        composite *= 0.5

    composite = min(composite, 100.0)

    result = {
        "topic_id": topic_id,
        "score_date": score_date,
        "google_trends_velocity": velocities_by_source.get("google_trends", 0.0),
        "reddit_velocity": velocities_by_source.get("reddit", 0.0),
        "kindle_velocity": velocities_by_source.get("kindle", 0.0),
        "tiktok_velocity": velocities_by_source.get("tiktok", 0.0),
        "youtube_velocity": 0.0,
        "platform_count": platform_count,
        "platform_breadth_score": round(breadth_score, 4),
        "composite_score": round(composite, 4),
        "composite_rank": None,
        "score_7d_change": None,
        "score_30d_change": None,
    }
    return result


def _get_historical_score(topic_id, score_date):
    rows = execute_query(
        "SELECT composite_score FROM topic_score WHERE topic_id = %s AND score_date = %s",
        (topic_id, score_date),
    )
    if rows:
        return float(rows[0]["composite_score"])
    return None


def _load_adaptation_topic_ids(topic_ids):
    if not topic_ids:
        return set()
    rows = execute_query(
        "SELECT DISTINCT topic_id FROM adaptation_signal WHERE topic_id = ANY(%s)",
        (topic_ids,),
    )
    return {int(row["topic_id"]) for row in rows if row.get("topic_id") is not None}


def _load_historical_scores(topic_ids, score_dates):
    if not topic_ids or not score_dates:
        return {}
    rows = execute_query(
        """
        SELECT topic_id, score_date, composite_score
        FROM topic_score
        WHERE topic_id = ANY(%s)
          AND score_date = ANY(%s)
        """,
        (topic_ids, score_dates),
    )
    return {
        (int(row["topic_id"]), row["score_date"]): float(row["composite_score"])
        for row in rows
        if row.get("topic_id") is not None and row.get("score_date") is not None
    }


def score_all_topics(
    score_date, progress_callback: Callable[[dict], None] | None = None
):
    topics = execute_query(
        "SELECT id FROM topic WHERE status IN ('active', 'watching') ORDER BY id"
    )
    if not topics:
        logger.warning("No active/watching topics found for scoring")
        return []

    topic_ids = [int(topic["id"]) for topic in topics if topic.get("id") is not None]
    velocities_by_topic = compute_all_velocities_for_topics(topic_ids, score_date)
    adaptation_topic_ids = _load_adaptation_topic_ids(topic_ids)

    scores = []
    total_topics = len(topic_ids)
    for index, topic_id in enumerate(topic_ids, start=1):
        try:
            score = compute_composite_score(
                topic_id,
                score_date,
                all_velocities=velocities_by_topic.get(topic_id, {}),
                has_adaptation=topic_id in adaptation_topic_ids,
            )
            scores.append(score)
        except Exception:
            logger.exception("Failed to compute score for topic_id=%s", topic_id)
        if progress_callback and (
            index % SCORING_PROGRESS_INTERVAL == 0 or index == total_topics
        ):
            progress_callback(
                {
                    "stage": "computing",
                    "topics_processed": index,
                    "topics_total": total_topics,
                }
            )

    scores.sort(key=lambda s: s["composite_score"], reverse=True)
    for rank, score in enumerate(scores, start=1):
        score["composite_rank"] = rank

    date_7d_ago = score_date - timedelta(days=7)
    date_30d_ago = score_date - timedelta(days=30)

    historical_scores = _load_historical_scores(
        topic_ids,
        [date_7d_ago, date_30d_ago],
    )

    for score in scores:
        topic_id = score["topic_id"]

        prev_7d = historical_scores.get((topic_id, date_7d_ago))
        if prev_7d is not None:
            score["score_7d_change"] = round(score["composite_score"] - prev_7d, 4)

        prev_30d = historical_scores.get((topic_id, date_30d_ago))
        if prev_30d is not None:
            score["score_30d_change"] = round(score["composite_score"] - prev_30d, 4)

    return scores


def save_scores(
    scores,
    score_date,
    batch_size: int = SCORING_SAVE_BATCH_SIZE,
    progress_callback: Callable[[dict], None] | None = None,
):
    if not scores:
        logger.info("No scores to save for %s", score_date)
        return

    total_scores = len(scores)
    for index, score in enumerate(scores, start=1):
        execute_write(
            """
            INSERT INTO topic_score (
                topic_id, score_date,
                google_trends_velocity, youtube_velocity, reddit_velocity,
                kindle_velocity, tiktok_velocity,
                platform_count, platform_breadth_score,
                composite_score, composite_rank,
                score_7d_change, score_30d_change
            ) VALUES (
                %(topic_id)s, %(score_date)s,
                %(google_trends_velocity)s, %(youtube_velocity)s, %(reddit_velocity)s,
                %(kindle_velocity)s, %(tiktok_velocity)s,
                %(platform_count)s, %(platform_breadth_score)s,
                %(composite_score)s, %(composite_rank)s,
                %(score_7d_change)s, %(score_30d_change)s
            )
            ON CONFLICT (topic_id, score_date) DO UPDATE SET
                google_trends_velocity = EXCLUDED.google_trends_velocity,
                youtube_velocity = EXCLUDED.youtube_velocity,
                reddit_velocity = EXCLUDED.reddit_velocity,
                kindle_velocity = EXCLUDED.kindle_velocity,
                tiktok_velocity = EXCLUDED.tiktok_velocity,
                platform_count = EXCLUDED.platform_count,
                platform_breadth_score = EXCLUDED.platform_breadth_score,
                composite_score = EXCLUDED.composite_score,
                composite_rank = EXCLUDED.composite_rank,
                score_7d_change = EXCLUDED.score_7d_change,
                score_30d_change = EXCLUDED.score_30d_change
            """,
            score,
        )
        if progress_callback and (index % batch_size == 0 or index == total_scores):
            progress_callback(
                {
                    "stage": "saving",
                    "topics_saved": index,
                    "topics_total": total_scores,
                }
            )

    logger.info("Saved %d scores for %s", len(scores), score_date)


def run_daily_scoring(score_date=None, progress_callback=None):
    if score_date is None:
        score_date = date.today()

    logger.info("Starting daily scoring for %s", score_date)

    scores = score_all_topics(score_date, progress_callback=progress_callback)
    save_scores(scores, score_date, progress_callback=progress_callback)

    logger.info(
        "Daily scoring complete: %d topics scored for %s", len(scores), score_date
    )
    return scores
