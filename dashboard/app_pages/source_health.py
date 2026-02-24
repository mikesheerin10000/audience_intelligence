import streamlit as st
from datetime import date

from db.connection import execute_query

st.title("Source Health")
st.caption("Check which data sources are active, when they last captured data, and how many topics are tracked.")


def get_source_stats(target_date):
    stats = {}
    sources = ['google_trends', 'youtube', 'reddit', 'kindle', 'tiktok', 'trade_press']
    for source in sources:
        rows = execute_query("""
            SELECT COUNT(*) as record_count,
                   MAX(captured_at) as last_capture
            FROM signal_snapshot
            WHERE source = %s AND snapshot_date = %s
        """, [source, target_date])
        stats[source] = dict(rows[0]) if rows else {'record_count': 0, 'last_capture': None}
    return stats


def get_discovery_counts(target_date):
    gt = execute_query("""
        SELECT COUNT(*) as cnt FROM google_trends_discovery WHERE discovery_date = %s
    """, [target_date])
    yt = execute_query("""
        SELECT COUNT(*) as cnt FROM youtube_discovery WHERE discovery_date = %s
    """, [target_date])
    return {
        'google_trends': gt[0]['cnt'] if gt else 0,
        'youtube': yt[0]['cnt'] if yt else 0,
    }


def get_topic_counts():
    rows = execute_query("""
        SELECT status, COUNT(*) as cnt FROM topic GROUP BY status
    """)
    return {r['status']: r['cnt'] for r in rows} if rows else {}


try:
    target_date = date.today()

    st.subheader("Topic Overview")
    topic_counts = get_topic_counts()
    if topic_counts:
        tc_cols = st.columns(len(topic_counts))
        for i, (status, count) in enumerate(topic_counts.items()):
            with tc_cols[i]:
                st.metric(status.title(), count)
    else:
        st.info("No topics in database yet")

    st.divider()
    st.subheader("Source Status")

    source_stats = get_source_stats(target_date)
    discovery_counts = get_discovery_counts(target_date)

    source_labels = {
        'google_trends': 'Google Trends',
        'youtube': 'YouTube',
        'reddit': 'Reddit',
        'kindle': 'Kindle',
        'tiktok': 'TikTok',
        'trade_press': 'Trade Press',
    }

    cols = st.columns(3)
    for i, (source, label) in enumerate(source_labels.items()):
        with cols[i % 3]:
            stats = source_stats.get(source, {})
            with st.container(border=True):
                st.markdown(f"**{label}**")
                st.metric("Records Today", stats.get('record_count', 0))
                last = stats.get('last_capture')
                st.caption(f"Last capture: {last if last else 'Never'}")
                if source in discovery_counts:
                    st.caption(f"Discoveries today: {discovery_counts[source]}")

    st.divider()
    st.subheader("Category Coverage")

    gt_cats = execute_query("SELECT COUNT(DISTINCT query_category) as cnt FROM google_trends_discovery")
    yt_queries = execute_query("SELECT COUNT(DISTINCT search_query) as cnt FROM youtube_discovery")
    reddit_subs = execute_query("SELECT COUNT(*) as cnt FROM reddit_community WHERE tracked = TRUE")
    kindle_cats = execute_query("SELECT COUNT(*) as cnt FROM kindle_category WHERE tracked = TRUE")

    cc1, cc2, cc3, cc4 = st.columns(4)
    with cc1:
        st.metric("GT Categories Scanned", gt_cats[0]['cnt'] if gt_cats else 0)
    with cc2:
        st.metric("YT Queries Used", yt_queries[0]['cnt'] if yt_queries else 0)
    with cc3:
        st.metric("Reddit Subs Tracked", reddit_subs[0]['cnt'] if reddit_subs else 0)
    with cc4:
        st.metric("Kindle Cats Tracked", kindle_cats[0]['cnt'] if kindle_cats else 0)

except Exception as e:
    st.error(f"Database error: {e}")
    st.info("Make sure PostgreSQL is running and the schema is initialized. "
            "Run migrations from the Operations page.")
    st.page_link("app_pages/operations.py", label="Go to Operations", icon="🔧")

