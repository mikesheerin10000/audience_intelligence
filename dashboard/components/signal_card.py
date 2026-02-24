import streamlit as st
import plotly.graph_objects as go
import pandas as pd


def render_signal_card(topic, scores_history=None):
    col1, col2, col3 = st.columns([3, 1, 2])

    with col1:
        st.markdown(f"### {topic['display_name']}")
        tags = []
        if topic.get("category"):
            tags.append(f"`{topic['category']}`")
        if topic.get("subcategory"):
            tags.append(f"`{topic['subcategory']}`")
        if topic.get("status"):
            tags.append(f"*{topic['status']}*")
        tags.append(f"`ID: {topic['id']}`")
        st.markdown(" ".join(tags))

    with col2:
        score = topic.get("composite_score", 0)
        change_7d = topic.get("score_7d_change")
        st.metric(
            label="Score",
            value=f"{score:.0f}",
            delta=f"{change_7d:+.1f}" if change_7d is not None else None,
        )

    with col3:
        render_platform_badges(topic)

    if scores_history and len(scores_history) > 1:
        render_sparkline(scores_history)


def render_platform_badges(topic):
    sources = {
        "Google": topic.get("google_trends_velocity"),
        "YouTube": topic.get("youtube_velocity"),
        "Reddit": topic.get("reddit_velocity"),
        "Kindle": topic.get("kindle_velocity"),
        "TikTok": topic.get("tiktok_velocity"),
    }
    badges = []
    for name, velocity in sources.items():
        if velocity is not None and velocity > 25:
            color = (
                "#2ecc71"
                if velocity > 60
                else "#f39c12"
                if velocity > 40
                else "#95a5a6"
            )
            badges.append(
                f'<span style="background-color:{color};color:white;padding:2px 8px;border-radius:12px;margin:2px;font-size:12px;">{name} {velocity:.0f}</span>'
            )
        else:
            badges.append(
                f'<span style="background-color:#ddd;color:#999;padding:2px 8px;border-radius:12px;margin:2px;font-size:12px;">{name}</span>'
            )
    st.markdown(" ".join(badges), unsafe_allow_html=True)


def render_sparkline(scores_history):
    df = pd.DataFrame(scores_history)
    if "score_date" not in df.columns or "composite_score" not in df.columns:
        return

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=df["score_date"],
            y=df["composite_score"],
            mode="lines",
            line=dict(color="#3498db", width=2),
            fill="tozeroy",
            fillcolor="rgba(52, 152, 219, 0.1)",
        )
    )
    fig.update_layout(
        height=60,
        margin=dict(l=0, r=0, t=0, b=0),
        xaxis=dict(visible=False),
        yaxis=dict(visible=False),
        showlegend=False,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def render_signal_card_clickable(topic, scores_history=None):
    with st.container():
        render_signal_card(topic, scores_history)
        if st.button("View Details", key=f"detail_{topic['id']}"):
            st.session_state["selected_topic_id"] = topic["id"]
            st.switch_page("app_pages/topic_detail.py")
        st.divider()
