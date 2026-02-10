import streamlit as st
from datetime import date, timedelta

from db.connection import execute_query
from dashboard.components.charts import trend_line_chart, velocity_radar_chart, multi_line_chart
from dashboard.components.platform_badges import render_velocity_badges, render_platform_count


def get_topic(topic_id):
    rows = execute_query("SELECT * FROM topic WHERE id = %s", [topic_id])
    return dict(rows[0]) if rows else None


def get_latest_score(topic_id):
    rows = execute_query("""
        SELECT * FROM topic_score
        WHERE topic_id = %s
        ORDER BY score_date DESC LIMIT 1
    """, [topic_id])
    return dict(rows[0]) if rows else None


def get_score_history(topic_id, days=90):
    return execute_query("""
        SELECT score_date, composite_score, google_trends_velocity,
               youtube_velocity, reddit_velocity, kindle_velocity,
               tiktok_velocity, platform_count
        FROM topic_score
        WHERE topic_id = %s AND score_date >= %s
        ORDER BY score_date ASC
    """, [topic_id, date.today() - timedelta(days=days)])


def get_signal_history(topic_id, source, days=90):
    return execute_query("""
        SELECT snapshot_date, metric_name, metric_value
        FROM signal_snapshot
        WHERE topic_id = %s AND source = %s AND snapshot_date >= %s
        ORDER BY snapshot_date ASC
    """, [topic_id, source, date.today() - timedelta(days=days)])


def get_youtube_videos(topic_id, limit=10):
    return execute_query("""
        SELECT video_id, video_title, channel_title, view_count,
               like_count, comment_count, publish_date
        FROM youtube_discovery
        WHERE topic_id = %s
        ORDER BY view_count DESC NULLS LAST
        LIMIT %s
    """, [topic_id, limit])


def get_fandom_profile(topic_id):
    rows = execute_query("""
        SELECT profile_json, generated_at, model_used
        FROM fandom_profile WHERE topic_id = %s
    """, [topic_id])
    return dict(rows[0]) if rows else None


def get_adaptation_signals(topic_id):
    return execute_query("""
        SELECT * FROM adaptation_signal
        WHERE topic_id = %s
        ORDER BY published_date DESC
    """, [topic_id])


topic_id = st.query_params.get("topic_id")
if not topic_id and 'selected_topic_id' in st.session_state:
    topic_id = st.session_state['selected_topic_id']

if not topic_id:
    st.warning("No topic selected. Go to What's Popping and click a topic.")
    st.stop()

topic_id = int(topic_id)

try:
    topic = get_topic(topic_id)
    if not topic:
        st.error(f"Topic {topic_id} not found")
        st.stop()

    st.title(topic['display_name'])

    col1, col2, col3 = st.columns(3)
    with col1:
        st.markdown(f"**Category:** {topic.get('category', 'N/A')}")
        st.markdown(f"**Status:** {topic.get('status', 'N/A')}")
    with col2:
        st.markdown(f"**First Detected:** {topic.get('first_detected', 'N/A')}")
        if topic.get('aliases'):
            st.markdown(f"**Aliases:** {', '.join(topic['aliases'])}")
    with col3:
        if topic.get('tags'):
            st.markdown(f"**Tags:** {', '.join(topic['tags'])}")

    st.divider()

    score = get_latest_score(topic_id)
    if score:
        st.subheader("Current Score")
        sc1, sc2, sc3 = st.columns(3)
        with sc1:
            st.metric("Composite Score", f"{score['composite_score']:.0f}",
                      delta=f"{score.get('score_7d_change', 0) or 0:+.1f} (7d)")
        with sc2:
            render_platform_count(score.get('platform_count', 0))
        with sc3:
            velocities = {
                "Google Trends": score.get('google_trends_velocity'),
                "YouTube": score.get('youtube_velocity'),
                "Reddit": score.get('reddit_velocity'),
                "Kindle": score.get('kindle_velocity'),
                "TikTok": score.get('tiktok_velocity'),
            }
            velocity_radar_chart({k: v for k, v in velocities.items() if v is not None})

        render_velocity_badges({
            "google_trends": score.get('google_trends_velocity'),
            "youtube": score.get('youtube_velocity'),
            "reddit": score.get('reddit_velocity'),
            "kindle": score.get('kindle_velocity'),
            "tiktok": score.get('tiktok_velocity'),
        })

    st.divider()
    st.subheader("Trend Charts")

    score_history = get_score_history(topic_id)
    if score_history:
        tab1, tab2 = st.tabs(["Composite Score", "Per-Platform Velocity"])
        with tab1:
            trend_line_chart(
                [dict(r) for r in score_history],
                x_col='score_date', y_col='composite_score',
                title="Composite Score Over Time",
            )
        with tab2:
            multi_line_chart(
                [dict(r) for r in score_history],
                x_col='score_date',
                y_cols=['google_trends_velocity', 'youtube_velocity',
                        'reddit_velocity', 'kindle_velocity', 'tiktok_velocity'],
                labels={
                    'google_trends_velocity': 'Google Trends',
                    'youtube_velocity': 'YouTube',
                    'reddit_velocity': 'Reddit',
                    'kindle_velocity': 'Kindle',
                    'tiktok_velocity': 'TikTok',
                },
                title="Platform Velocity Over Time",
            )

    gt_signals = get_signal_history(topic_id, 'google_trends')
    yt_signals = get_signal_history(topic_id, 'youtube')

    if gt_signals:
        st.subheader("Google Trends Detail")
        interest_data = [dict(r) for r in gt_signals if r['metric_name'] == 'interest_over_time']
        if interest_data:
            trend_line_chart(interest_data, 'snapshot_date', 'metric_value',
                           title="Search Interest Over Time", color="#4285F4")

    if yt_signals:
        st.subheader("YouTube Detail")
        view_data = [dict(r) for r in yt_signals if r['metric_name'] == 'total_views_7d']
        if view_data:
            trend_line_chart(view_data, 'snapshot_date', 'metric_value',
                           title="Total Views (7d)", color="#FF0000")

    videos = get_youtube_videos(topic_id)
    if videos:
        st.subheader("Recent YouTube Videos")
        for v in videos:
            vc1, vc2 = st.columns([3, 1])
            with vc1:
                st.markdown(f"**{v['video_title']}**")
                st.caption(f"Channel: {v.get('channel_title', 'N/A')} | Published: {v.get('publish_date', 'N/A')}")
            with vc2:
                views = v.get('view_count', 0) or 0
                st.metric("Views", f"{views:,}")

    profile = get_fandom_profile(topic_id)
    if profile and profile.get('profile_json'):
        st.divider()
        st.subheader("Fandom Profile")
        pj = profile['profile_json']
        if isinstance(pj, dict):
            if pj.get('summary'):
                st.markdown(pj['summary'])
            if pj.get('why_growing'):
                st.markdown(f"**Why Growing:** {pj['why_growing']}")
            if pj.get('tv_adaptation_potential'):
                tv = pj['tv_adaptation_potential']
                st.markdown("**TV Adaptation Potential:**")
                if tv.get('format_suggestions'):
                    st.markdown(f"- Formats: {', '.join(tv['format_suggestions'])}")
                if tv.get('comparable_shows'):
                    st.markdown(f"- Comparable: {', '.join(tv['comparable_shows'])}")
                if tv.get('unique_angle'):
                    st.markdown(f"- Unique angle: {tv['unique_angle']}")
            if pj.get('pitch_hook'):
                st.info(f"**Pitch Hook:** {pj['pitch_hook']}")
        st.caption(f"Generated: {profile.get('generated_at', 'N/A')} | Model: {profile.get('model_used', 'N/A')}")

    adaptations = get_adaptation_signals(topic_id)
    if adaptations:
        st.divider()
        st.subheader("Adaptation Tracker")
        for a in adaptations:
            st.markdown(f"- **{a.get('signal_type', '')}**: {a.get('title', '')} ({a.get('network_or_platform', '')}) - {a.get('source_name', '')}")

    st.divider()
    col_a, col_b = st.columns(2)
    with col_a:
        if st.button("Generate / Refresh Fandom Profile"):
            st.info("Fandom profile generation will be available in Phase 3")
    with col_b:
        if st.button("Export Pitch Evidence"):
            st.info("Pitch export will be available in Phase 3")

except Exception as e:
    st.error(f"Error loading topic: {e}")

