SOURCE_WEIGHTS = {
    "google_trends": 1.0,
    "youtube": 1.0,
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
    "wikipedia": 12,
    "reddit": 15,
    "tiktok": 12,
    "instagram": 10,
    "youtube": 12,
    "web_intel": 12,
}

# TODO: Revisit these demo-aggressive thresholds after the client demo once the
# queue has more real corroborated examples.
TRIAGE_THRESHOLDS = {
    "high": 30,
    "medium": 20,
}

BREADTH_BONUS_PER_SOURCE = 10
STRONG_SIGNAL_BONUS = 10
KINDLE_AUTO_SURFACE_SCORE_THRESHOLD = 28
KINDLE_AUTO_SURFACE_MIN_ORIGIN_SCORE = 6

ABSOLUTE_THRESHOLDS = {
    "interest_over_time": 50,
    "interest_7d_avg": 50,
    "related_rising_count": 5,
    "breakout_flag": 1,
    "video_count_7d": 20,
    "total_views_7d": 100000,
    "avg_views_per_video": 5000,
    "creator_count": 10,
    "comment_volume_7d": 500,
    "top_video_views": 50000,
    "subscriber_count": 10000,
    "subscriber_growth_7d": 500,
    "active_users": 200,
    "posts_per_day_avg": 10,
    "comments_per_post_avg": 5,
    "community_count": 3,
    "hashtag_interest": 50,
}
