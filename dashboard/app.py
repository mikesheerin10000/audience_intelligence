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

whats_popping = st.Page(
    "app_pages/whats_popping.py", title="What's Popping", icon="📊", default=True
)
kindle_discovery = st.Page(
    "app_pages/kindle_monitor.py", title="Kindle Discovery", icon="📚"
)
topic_detail = st.Page("app_pages/topic_detail.py", title="Topic Detail", icon="🔍")
backtests = st.Page("app_pages/backtests.py", title="Backtests", icon="📈")
source_health = st.Page("app_pages/source_health.py", title="Source Health", icon="🏥")
settings_page = st.Page("app_pages/settings.py", title="Settings", icon="⚙️")

pg = st.navigation({
    "Discover": [whats_popping, kindle_discovery],
    "Analyze": [topic_detail, backtests],
    "Admin": [source_health, settings_page],
})

with st.sidebar:
    st.title("Audience Intelligence")
    st.caption("Cross-platform attention radar for TV development")
    st.divider()

pg.run()
