SOURCE_WEIGHTS = {
    "google_trends": 1.0,
    "reddit": 0.9,
    "kindle": 0.7,
    "tiktok": 0.6,
    # "trade_press": 0.3,
}

BREADTH_MULTIPLIERS = {
    1: 1.0,
    2: 1.8,
    3: 2.8,
    4: 3.5,
    5: 4.0,
}

SIGNAL_THRESHOLD = 25

CORROBORATION_WEIGHTS = {
    "google_trends": 15,
    "serpapi_news": 16,
    "serpapi_organic": 10,
    "kindle": 14,
    "tiktok": 12,
    "reddit": 6,
    "wikipedia": 4,
    "instagram": 10,
}

# Tuned to keep the agent findings queue intentionally selective: most
# single-source or borderline alerts should stay in review or noise instead of
# surfacing as high-confidence findings.
TRIAGE_THRESHOLDS = {
    "high": 35,
    "medium": 32,
}

BREADTH_BONUS_PER_SOURCE = 10
STRONG_SIGNAL_BONUS = 10
# Kindle auto-surface is now a narrow escape hatch for strong medium alerts,
# not a second broad path into the findings queue.
KINDLE_AUTO_SURFACE_SCORE_THRESHOLD = 34
KINDLE_AUTO_SURFACE_MIN_ORIGIN_SCORE = 8
KINDLE_HIGH_MIN_CONFIRMING_SOURCES = 2

ABSOLUTE_THRESHOLDS = {
    "interest_over_time": 50,
    "interest_7d_avg": 50,
    "related_rising_count": 5,
    "breakout_flag": 1,
    "subscriber_count": 10000,
    "subscriber_growth_7d": 500,
    "active_users": 200,
    "posts_per_day_avg": 10,
    "comments_per_post_avg": 5,
    "community_count": 3,
    "hashtag_interest": 50,
}
