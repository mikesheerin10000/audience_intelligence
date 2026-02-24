import streamlit as st

from db.connection import execute_query, execute_write
from config.scoring_weights import SOURCE_WEIGHTS, BREADTH_MULTIPLIERS

st.title("Settings")
st.caption("Adjust scoring weights, manage topics, and view configured search categories.")

tab1, tab2, tab3 = st.tabs(["Scoring Weights", "Topic Management", "Categories"])

with tab1:
    st.subheader("Source Weights")
    st.caption("Adjust how much each platform contributes to composite scores")

    new_weights = {}
    for source, weight in SOURCE_WEIGHTS.items():
        new_weights[source] = st.slider(
            source.replace("_", " ").title(),
            min_value=0.0, max_value=2.0, value=float(weight), step=0.1,
            key=f"weight_{source}",
        )

    st.subheader("Breadth Multipliers")
    st.caption("How much the score increases with more platforms showing signal")
    for count, mult in BREADTH_MULTIPLIERS.items():
        st.text(f"{count} platform(s): {mult}x")

    st.info("Weight changes require a code update in config/scoring_weights.py for now. "
            "Persisted config coming in a future update.")

with tab2:
    st.subheader("Topic Management")

    try:
        topics = execute_query("""
            SELECT id, slug, display_name, category, status, aliases,
                   first_detected
            FROM topic ORDER BY display_name
        """)

        if topics:
            for topic in topics:
                with st.expander(f"{topic['display_name']} ({topic['status']})"):
                    tc1, tc2 = st.columns(2)
                    with tc1:
                        st.text(f"Slug: {topic['slug']}")
                        st.text(f"Category: {topic.get('category', 'N/A')}")
                        st.text(f"First detected: {topic.get('first_detected', 'N/A')}")
                        if topic.get('aliases'):
                            st.text(f"Aliases: {', '.join(topic['aliases'])}")
                    with tc2:
                        new_status = st.selectbox(
                            "Status",
                            ["active", "watching", "archived", "already_tv"],
                            index=["active", "watching", "archived", "already_tv"].index(topic['status'])
                            if topic['status'] in ["active", "watching", "archived", "already_tv"] else 0,
                            key=f"status_{topic['id']}",
                        )
                        if new_status != topic['status']:
                            if st.button(f"Update Status", key=f"update_{topic['id']}"):
                                execute_write(
                                    "UPDATE topic SET status = %s, updated_at = NOW() WHERE id = %s",
                                    [new_status, topic['id']]
                                )
                                st.success(f"Updated {topic['display_name']} to {new_status}")
                                st.rerun()

                        new_alias = st.text_input("Add Alias", key=f"alias_{topic['id']}")
                        if new_alias and st.button("Add", key=f"add_alias_{topic['id']}"):
                            execute_write(
                                "UPDATE topic SET aliases = array_append(aliases, %s), updated_at = NOW() WHERE id = %s",
                                [new_alias, topic['id']]
                            )
                            st.success(f"Added alias '{new_alias}'")
                            st.rerun()
        else:
            st.info("No topics yet. Run the daily pipeline to discover topics.")
    except Exception as e:
        st.error(f"Error: {e}")

with tab3:
    st.subheader("Google Trends Categories")
    from config.categories import TREND_CATEGORIES
    for name, cat_id in TREND_CATEGORIES.items():
        st.text(f"{name}: {cat_id}")

    st.subheader("YouTube Search Queries")
    from config.categories import GENRE_SEARCH_QUERIES
    st.text(f"{len(GENRE_SEARCH_QUERIES)} queries configured")
    with st.expander("View all queries"):
        for q in GENRE_SEARCH_QUERIES:
            st.text(f"- {q}")

