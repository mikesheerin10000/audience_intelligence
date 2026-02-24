import streamlit as st
from datetime import date, timedelta

from db.connection import execute_query, execute_write
from engine.topic_resolver import create_topic
from dashboard.components.signal_card import render_signal_card_clickable
from dashboard.components.alert_card import render_alerts_section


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


def get_alerts(score_date):
    date_7d_ago = score_date - timedelta(days=7)
    query = """
        WITH current_scores AS (
            SELECT ts.topic_id, t.display_name,
                   ts.composite_score, ts.composite_rank,
                   ts.score_7d_change, ts.platform_count
            FROM topic_score ts
            JOIN topic t ON ts.topic_id = t.id
            WHERE ts.score_date = %s
        ),
        prev_scores AS (
            SELECT ts.topic_id, ts.composite_rank, ts.platform_count
            FROM topic_score ts
            WHERE ts.score_date = %s
        ),
        breakouts AS (
            SELECT DISTINCT topic_id, source
            FROM signal_snapshot
            WHERE metric_name = 'breakout_flag'
              AND snapshot_date = %s
              AND (metric_value >= 1
                   OR metadata->>'growth_label' = 'Breakout')
        )
        SELECT c.topic_id, c.display_name, c.composite_score,
               c.composite_rank, c.score_7d_change, c.platform_count,
               p.composite_rank AS prev_rank, p.platform_count AS prev_platform_count,
               b.source AS breakout_source
        FROM current_scores c
        LEFT JOIN prev_scores p ON c.topic_id = p.topic_id
        LEFT JOIN breakouts b ON c.topic_id = b.topic_id
        WHERE c.score_7d_change > 15
           OR (c.platform_count > COALESCE(p.platform_count, 0))
           OR b.source IS NOT NULL
           OR (c.composite_rank <= 5 AND (p.composite_rank IS NULL OR p.composite_rank > 5))
        ORDER BY c.composite_score DESC
    """
    return execute_query(query, [score_date, date_7d_ago, score_date])


def build_alerts(rows):
    alerts = []
    seen = set()
    for row in rows:
        name = row["display_name"]
        tid = row["topic_id"]

        change = row.get("score_7d_change")
        if change and change > 15:
            key = (tid, "score_spike")
            if key not in seen:
                seen.add(key)
                alerts.append({
                    "type": "score_spike",
                    "topic_id": tid,
                    "headline": f"{name}: score jumped +{change:.0f} in 7 days",
                    "detail": f"Now at {row['composite_score']:.0f} (rank #{row['composite_rank']})",
                })

        if row.get("breakout_source"):
            key = (tid, "breakout")
            if key not in seen:
                seen.add(key)
                src = row["breakout_source"].replace("_", " ").title()
                alerts.append({
                    "type": "breakout",
                    "topic_id": tid,
                    "headline": f"{name}: {src} BREAKOUT detected",
                    "detail": f"Score: {row['composite_score']:.0f}",
                })

        prev_plat = row.get("prev_platform_count") or 0
        curr_plat = row.get("platform_count") or 0
        if curr_plat > prev_plat:
            key = (tid, "new_platform")
            if key not in seen:
                seen.add(key)
                alerts.append({
                    "type": "new_platform",
                    "topic_id": tid,
                    "headline": f"{name}: now on {curr_plat} platforms (was {prev_plat})",
                    "detail": f"Score: {row['composite_score']:.0f}",
                })

        prev_rank = row.get("prev_rank")
        curr_rank = row.get("composite_rank")
        if curr_rank and curr_rank <= 5 and (prev_rank is None or prev_rank > 5):
            key = (tid, "new_top5")
            if key not in seen:
                seen.add(key)
                alerts.append({
                    "type": "new_top5",
                    "topic_id": tid,
                    "headline": f"{name} entered top 5",
                    "detail": f"Rank #{curr_rank} with score {row['composite_score']:.0f}",
                })

    return alerts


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
st.caption("Topics ranked by cross-platform momentum. Higher scores mean stronger signals across more platforms.")

with st.expander("Create New Topic"):
    new_title = st.text_input("Title", key="new_topic_title")
    new_category = st.selectbox("Category", [
        "Fantasy/Romance", "Contemporary Romance", "Historical Romance",
        "Historical Fiction", "Science Fiction", "Fantasy", "Thriller/Mystery",
        "Horror", "Literary Fiction", "Food/Cooking", "Home/Organization",
        "Gaming", "Drama", "Other",
    ], key="new_topic_category")
    if st.button("Create Topic", key="create_topic_btn"):
        if new_title.strip():
            new_id = create_topic(new_title.strip(), category=new_category)
            st.session_state["selected_topic_id"] = new_id
            st.toast(f"Created topic: {new_title.strip()}")
            st.switch_page("app_pages/topic_detail.py")
        else:
            st.warning("Enter a title")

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
    min_platforms = st.selectbox("Min Platforms", [0, 1, 2, 3], index=0)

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
        st.warning("No scored topics found. Run the daily pipeline to discover and score topics.")
        st.page_link("app_pages/operations.py", label="Go to Operations", icon="🔧")
    else:
        try:
            alert_rows = get_alerts(target_date)
            alerts = build_alerts(alert_rows)
            render_alerts_section(alerts)
        except Exception:
            pass

        st.markdown(f"**{len(topics)} topics** scored for {target_date}")
        for topic in topics:
            history = get_score_history(topic['id'])
            render_signal_card_clickable(dict(topic), [dict(h) for h in history] if history else None)

except Exception as e:
    st.error(f"Database error: {e}")
    st.info("Make sure PostgreSQL is running and the schema is initialized. "
            "Run migrations and seed data from the Operations page.")
    st.page_link("app_pages/operations.py", label="Go to Operations", icon="🔧")

with st.sidebar:
    st.subheader("New Discoveries")
    st.caption("Trending topics detected by the pipeline that aren't tracked yet. Click **Track** to create a topic and start monitoring.")
    try:
        gt_unresolved, yt_unresolved = get_unresolved_discoveries()
        if gt_unresolved:
            st.markdown("**Google Trends**")
            for i, d in enumerate(gt_unresolved[:10]):
                label = f"{d.get('growth_label', '')} " if d.get('growth_label') else ""
                col_text, col_btn = st.columns([4, 1])
                with col_text:
                    st.markdown(f"{label}**{d['topic_title']}** ({d.get('query_category', '')})")
                with col_btn:
                    if st.button("Track", key=f"gt_promote_{i}"):
                        new_id = create_topic(d["topic_title"])
                        execute_write(
                            "UPDATE google_trends_discovery SET topic_id = %s WHERE topic_title = %s AND topic_id IS NULL",
                            [new_id, d["topic_title"]],
                        )
                        st.session_state["selected_topic_id"] = new_id
                        st.toast(f"Now tracking: {d['topic_title']}")
                        st.switch_page("app_pages/topic_detail.py")
        if yt_unresolved:
            st.markdown("**YouTube**")
            for i, d in enumerate(yt_unresolved[:10]):
                col_text, col_btn = st.columns([4, 1])
                with col_text:
                    st.markdown(f"**{d['topic_title'][:60]}** ({d.get('query_category', '')})")
                with col_btn:
                    if st.button("Track", key=f"yt_promote_{i}"):
                        new_id = create_topic(d["topic_title"][:120])
                        st.session_state["selected_topic_id"] = new_id
                        st.toast(f"Now tracking: {d['topic_title'][:60]}")
                        st.switch_page("app_pages/topic_detail.py")
        if not gt_unresolved and not yt_unresolved:
            st.caption("No unresolved discoveries")
    except Exception:
        st.caption("Run the pipeline to see discoveries")

