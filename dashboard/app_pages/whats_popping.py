import streamlit as st
from datetime import date, timedelta

from db.connection import execute_query
from dashboard.components.signal_card import render_signal_card_clickable


def get_scored_topics(score_date, category_filter=None, min_platforms=1,
                      status_filter=None, limit=50):
    query = """
        SELECT t.id, t.slug, t.display_name, t.category, t.subcategory,
               t.status, t.first_detected, t.tags,
               ts.composite_score, ts.composite_rank,
               ts.google_trends_velocity, ts.youtube_velocity,
               ts.reddit_velocity, ts.kindle_velocity, ts.tiktok_velocity,
               ts.platform_count, ts.platform_breadth_score,
               ts.score_7d_change, ts.score_30d_change
        FROM topic t
        JOIN topic_score ts ON t.id = ts.topic_id
        WHERE ts.score_date = %s
          AND ts.platform_count >= %s
    """
    params = [score_date, min_platforms]

    if category_filter and category_filter != "All":
        query += " AND t.category = %s"
        params.append(category_filter)

    if status_filter and status_filter != "All":
        query += " AND t.status = %s"
        params.append(status_filter)

    query += " ORDER BY ts.composite_score DESC LIMIT %s"
    params.append(limit)

    return execute_query(query, params)


def get_score_history(topic_id, days=30):
    query = """
        SELECT score_date, composite_score
        FROM topic_score
        WHERE topic_id = %s AND score_date >= %s
        ORDER BY score_date ASC
    """
    return execute_query(query, [topic_id, date.today() - timedelta(days=days)])


def get_categories():
    rows = execute_query("SELECT DISTINCT category FROM topic WHERE category IS NOT NULL ORDER BY category")
    return ["All"] + [r['category'] for r in rows]


def get_unresolved_discoveries():
    gt_query = """
        SELECT topic_title, growth_label, query_category, discovery_date
        FROM google_trends_discovery
        WHERE topic_id IS NULL
        ORDER BY discovery_date DESC
        LIMIT 20
    """
    yt_query = """
        SELECT video_title as topic_title, search_query as query_category, discovery_date
        FROM youtube_discovery
        WHERE topic_id IS NULL
        ORDER BY discovery_date DESC
        LIMIT 20
    """
    gt = execute_query(gt_query)
    yt = execute_query(yt_query)
    return gt, yt


st.title("What's Popping")
st.caption("Topics ranked by cross-platform momentum")

col1, col2, col3, col4 = st.columns(4)

with col1:
    try:
        categories = get_categories()
    except Exception:
        categories = ["All"]
    category_filter = st.selectbox("Category", categories)

with col2:
    time_window = st.selectbox("Time Window", ["Today", "7 days", "30 days"])

with col3:
    min_platforms = st.selectbox("Min Platforms", [1, 2, 3, 4, 5], index=0)

with col4:
    status_filter = st.selectbox("Status", ["All", "active", "watching", "archived"])

if time_window == "Today":
    target_date = date.today()
elif time_window == "7 days":
    target_date = date.today()
else:
    target_date = date.today()

try:
    topics = get_scored_topics(target_date, category_filter, min_platforms, status_filter)

    if not topics:
        recent = execute_query(
            "SELECT MAX(score_date) as latest FROM topic_score"
        )
        if recent and recent[0]['latest']:
            target_date = recent[0]['latest']
            topics = get_scored_topics(target_date, category_filter, min_platforms, status_filter)
            st.info(f"Showing latest available data from {target_date}")

    if not topics:
        st.warning("No scored topics found. Run the daily pipeline to populate data.")
        st.code("python jobs/daily_discovery.py", language="bash")
    else:
        st.markdown(f"**{len(topics)} topics** scored for {target_date}")
        for topic in topics:
            history = get_score_history(topic['id'])
            render_signal_card_clickable(dict(topic), [dict(h) for h in history] if history else None)

except Exception as e:
    st.error(f"Database error: {e}")
    st.info("Make sure PostgreSQL is running and the schema is initialized.")
    st.code("psql -f db/schema.sql fandom_radar", language="bash")

with st.sidebar:
    st.subheader("New Discoveries")
    try:
        gt_unresolved, yt_unresolved = get_unresolved_discoveries()
        if gt_unresolved:
            st.markdown("**Google Trends**")
            for d in gt_unresolved[:10]:
                label = f"{d.get('growth_label', '')} " if d.get('growth_label') else ""
                st.markdown(f"- {label}**{d['topic_title']}** ({d.get('query_category', '')})")
        if yt_unresolved:
            st.markdown("**YouTube**")
            for d in yt_unresolved[:10]:
                st.markdown(f"- **{d['topic_title'][:60]}** ({d.get('query_category', '')})")
        if not gt_unresolved and not yt_unresolved:
            st.caption("No unresolved discoveries")
    except Exception:
        st.caption("Run the pipeline to see discoveries")

