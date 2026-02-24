import sys
from pathlib import Path

import streamlit as st

# Streamlit changes the working directory to the script's folder (./dashboard),
# which makes top-level imports like `import db` fail unless the repo root is
# on `sys.path`.
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

st.set_page_config(
    page_title="Audience Intelligence",
    page_icon="📡",
    layout="wide",
    initial_sidebar_state="expanded",
)

daily_brief = st.Page(
    "app_pages/daily_brief.py", title="Daily Brief", icon="📋", default=True
)
kindle_discovery = st.Page(
    "app_pages/kindle_monitor.py", title="Kindle Discovery", icon="📚"
)
topic_detail = st.Page("app_pages/topic_detail.py", title="Topic Detail", icon="🔍")
backtests = st.Page("app_pages/backtests.py", title="Backtests", icon="📈")
time_machine = st.Page("app_pages/time_machine.py", title="Time Machine", icon="⏪")
source_health = st.Page("app_pages/source_health.py", title="Source Health", icon="🏥")
source_config = st.Page("app_pages/source_config.py", title="Source Config", icon="🗂️")
operations = st.Page("app_pages/operations.py", title="Operations", icon="🔧")
settings_page = st.Page("app_pages/settings.py", title="Settings", icon="⚙️")

pg = st.navigation({
    "Operate": [operations],
    "Discover": [daily_brief, kindle_discovery],
    "Analyze": [topic_detail, backtests, time_machine],
    "Admin": [source_health, source_config, settings_page],
})

with st.sidebar:
    st.title("Audience Intelligence")
    st.caption("Cross-platform attention radar for TV development")

    try:
        from db.connection import execute_query
        last_run = execute_query(
            "SELECT MAX(score_date) as d FROM topic_score"
        )
        topic_count = execute_query(
            "SELECT COUNT(*) as n FROM topic WHERE status = 'active'"
        )
        d = last_run[0]["d"] if last_run and last_run[0]["d"] else None
        n = topic_count[0]["n"] if topic_count else 0
        if d:
            from datetime import date
            days_ago = (date.today() - d).days
            freshness = "today" if days_ago == 0 else f"{days_ago}d ago"
            st.caption(f"Last scored: **{freshness}** ({d}) -- {n} active topics")
        elif n > 0:
            st.caption(f"{n} active topics -- not yet scored")
        else:
            st.caption("No topics yet. Go to **Operations** to run the pipeline.")
    except Exception:
        pass

    st.divider()

    with st.expander("How this works", expanded=False):
        st.markdown(
            "1. **Run the pipeline** (Operations) to scan Kindle bestseller "
            "lists for organic BSR spikes and collect signals.\n"
            "2. **Check Daily Brief** to see what changed -- real metric values "
            "with week-over-week direction.\n"
            "3. **Review Kindle Discovery** to triage BSR alerts, GT/YT discoveries, "
            "and promote promising books to tracked topics.\n"
            "4. **Drill into Topic Detail** -- each topic is measured across "
            "Google Trends, Reddit, Wikipedia, AO3, Goodreads, YouTube, and Tumblr.\n"
            "5. **Backfill history** (Operations > Backfills) to pull historical "
            "data for deeper analysis."
        )

pg.run()
