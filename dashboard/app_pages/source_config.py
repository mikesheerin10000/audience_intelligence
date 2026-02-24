import json
import sys
from pathlib import Path

import streamlit as st
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from db.connection import execute_query, execute_write
from scripts.sync_topic_config import (
    YAML_PATH,
    export_from_db,
    load_yaml,
    save_yaml,
    sync_single_topic,
)

st.title("Source Config")
st.caption("Coverage matrix and per-topic source configuration editor.")

ALL_SOURCES = [
    "wikipedia", "ao3", "goodreads", "tumblr", "youtube",
    "keepa", "kindle", "reddit", "google_trends",
]

SOURCE_LABELS = {
    "wikipedia": "Wiki",
    "ao3": "AO3",
    "goodreads": "GR",
    "tumblr": "Tumblr",
    "youtube": "YT",
    "keepa": "Keepa",
    "kindle": "Kindle",
    "reddit": "Reddit",
    "google_trends": "GTrends",
}


def get_coverage_data():
    topics = execute_query(
        "SELECT id, display_name, source_config FROM topic "
        "WHERE status = 'active' ORDER BY id"
    )

    snapshot_sources = execute_query("""
        SELECT topic_id, source, COUNT(*) as cnt
        FROM signal_snapshot
        WHERE topic_id IN (SELECT id FROM topic WHERE status = 'active')
        GROUP BY topic_id, source
    """)
    has_data = {}
    for r in snapshot_sources:
        has_data.setdefault(r["topic_id"], set()).add(r["source"])

    kindle_linked = execute_query(
        "SELECT DISTINCT topic_id FROM kindle_category WHERE topic_id IS NOT NULL"
    )
    kindle_topics = {r["topic_id"] for r in kindle_linked}

    reddit_linked = execute_query(
        "SELECT DISTINCT topic_id FROM reddit_community WHERE topic_id IS NOT NULL"
    )
    reddit_topics = {r["topic_id"] for r in reddit_linked}

    return topics, has_data, kindle_topics, reddit_topics


def render_coverage_matrix():
    topics, has_data, kindle_topics, reddit_topics = get_coverage_data()

    rows = []
    for t in topics:
        tid = t["id"]
        sc = t.get("source_config") or {}
        if isinstance(sc, str):
            sc = json.loads(sc)

        row = {"Topic": f"{t['display_name']} ({tid})"}
        for src in ALL_SOURCES:
            data_sources = has_data.get(tid, set())
            if src == "kindle":
                has = tid in kindle_topics or "kindle" in data_sources
                configured = tid in kindle_topics or "keepa" in sc
            elif src == "reddit":
                has = tid in reddit_topics or "reddit" in data_sources
                configured = tid in reddit_topics
            elif src == "google_trends":
                has = "google_trends" in data_sources
                configured = has
            else:
                has = src in data_sources
                configured = src in sc

            if has:
                row[SOURCE_LABELS[src]] = "Data"
            elif configured:
                row[SOURCE_LABELS[src]] = "Configured"
            else:
                row[SOURCE_LABELS[src]] = "---"
        rows.append(row)

    import pandas as pd
    df = pd.DataFrame(rows)
    df = df.set_index("Topic")

    def color_cell(val):
        if val == "Data":
            return "background-color: #d4edda; color: #155724"
        elif val == "Configured":
            return "background-color: #fff3cd; color: #856404"
        return "color: #999"

    styled = df.style.map(color_cell)
    st.dataframe(styled, use_container_width=True, height=min(len(rows) * 40 + 40, 600))


def render_topic_editor():
    st.subheader("Topic Config Editor")

    try:
        data = load_yaml()
    except FileNotFoundError:
        st.warning(f"YAML file not found at {YAML_PATH}. Use 'Export All from DB' to create it.")
        return

    slug_list = list(data.keys())
    labels = [f"{data[s]['display_name']} ({data[s]['topic_id']})" for s in slug_list]

    selected_idx = st.selectbox("Select topic", range(len(slug_list)), format_func=lambda i: labels[i])
    selected_slug = slug_list[selected_idx]
    selected_entry = data[selected_slug]

    topic_yaml = yaml.dump(
        {selected_slug: selected_entry},
        default_flow_style=False,
        allow_unicode=True,
        sort_keys=False,
        width=120,
    )

    edited = st.text_area(
        "YAML config",
        value=topic_yaml,
        height=400,
        key=f"yaml_editor_{selected_slug}",
    )

    col1, col2 = st.columns(2)
    with col1:
        if st.button("Save & Sync to DB", type="primary"):
            try:
                parsed = yaml.safe_load(edited)
                if not isinstance(parsed, dict) or len(parsed) != 1:
                    st.error("YAML must contain exactly one top-level key (the topic slug).")
                    return

                new_slug = list(parsed.keys())[0]
                new_entry = parsed[new_slug]

                if "topic_id" not in new_entry:
                    st.error("Missing required field: topic_id")
                    return
                if "display_name" not in new_entry:
                    st.error("Missing required field: display_name")
                    return

                if new_slug != selected_slug:
                    del data[selected_slug]
                data[new_slug] = new_entry
                save_yaml(data)

                sync_single_topic(new_slug, new_entry)
                st.success(f"Saved and synced {new_entry['display_name']} (topic {new_entry['topic_id']})")
                st.rerun()
            except yaml.YAMLError as e:
                st.error(f"Invalid YAML: {e}")
            except Exception as e:
                st.error(f"Error saving: {e}")

    with col2:
        if st.button("Reset (reload from file)"):
            st.rerun()


try:
    st.subheader("Coverage Matrix")
    st.caption("Green = has data in signal_snapshot | Orange = configured but no data yet | Gray = not configured")
    render_coverage_matrix()

    st.divider()
    render_topic_editor()

    st.divider()
    if st.button("Export All from DB"):
        export_from_db()
        st.success(f"Exported to {YAML_PATH}")
        st.rerun()

except Exception as e:
    st.error(f"Error: {e}")
    st.info("Make sure PostgreSQL is running and config/topics.yaml exists.")
