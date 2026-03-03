import logging
from datetime import date, timedelta

from config.scoring_weights import BREADTH_MULTIPLIERS, SIGNAL_THRESHOLD, SOURCE_WEIGHTS
from db.connection import execute_query, execute_write
from engine.spike_detector import compute_all_velocities

logger = logging.getLogger(__name__)

SOURCE_VELOCITY_COLUMN = {
    "google_trends": "google_trends_velocity",
    # "youtube": "youtube_velocity",
    "reddit": "reddit_velocity",
    "kindle": "kindle_velocity",
    # "tiktok": "tiktok_velocity",
}


def has_existing_adaptation(topic_id):
    rows = execute_query(
        "SELECT 1 FROM adaptation_signal WHERE topic_id = %s LIMIT 1",
        (topic_id,),
    )
    return len(rows) > 0


def compute_composite_score(topic_id, score_date):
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

    if has_existing_adaptation(topic_id):
        composite *= 0.5

    composite = min(composite, 100.0)

    result = {
        "topic_id": topic_id,
        "score_date": score_date,
        "google_trends_velocity": velocities_by_source.get("google_trends", 0.0),
        "youtube_velocity": velocities_by_source.get("youtube", 0.0),
        "reddit_velocity": velocities_by_source.get("reddit", 0.0),
        "kindle_velocity": velocities_by_source.get("kindle", 0.0),
        "tiktok_velocity": velocities_by_source.get("tiktok", 0.0),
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


def score_all_topics(score_date):
    topics = execute_query(
        "SELECT id FROM topic WHERE status IN ('active', 'watching') ORDER BY id"
    )
    if not topics:
        logger.warning("No active/watching topics found for scoring")
        return []

    scores = []
    for topic in topics:
        topic_id = topic["id"]
        try:
            score = compute_composite_score(topic_id, score_date)
            scores.append(score)
        except Exception:
            logger.exception("Failed to compute score for topic_id=%s", topic_id)

    scores.sort(key=lambda s: s["composite_score"], reverse=True)
    for rank, score in enumerate(scores, start=1):
        score["composite_rank"] = rank

    date_7d_ago = score_date - timedelta(days=7)
    date_30d_ago = score_date - timedelta(days=30)

    for score in scores:
        topic_id = score["topic_id"]

        prev_7d = _get_historical_score(topic_id, date_7d_ago)
        if prev_7d is not None:
            score["score_7d_change"] = round(score["composite_score"] - prev_7d, 4)

        prev_30d = _get_historical_score(topic_id, date_30d_ago)
        if prev_30d is not None:
            score["score_30d_change"] = round(score["composite_score"] - prev_30d, 4)

    return scores


def save_scores(scores, score_date):
    if not scores:
        logger.info("No scores to save for %s", score_date)
        return

    for score in scores:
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

    logger.info("Saved %d scores for %s", len(scores), score_date)


def run_daily_scoring(score_date=None):
    if score_date is None:
        score_date = date.today()

    logger.info("Starting daily scoring for %s", score_date)

    scores = score_all_topics(score_date)
    save_scores(scores, score_date)

    logger.info(
        "Daily scoring complete: %d topics scored for %s", len(scores), score_date
    )
    return scores
