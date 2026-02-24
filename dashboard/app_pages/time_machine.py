import streamlit as st
import plotly.graph_objects as go
import pandas as pd
from datetime import date, timedelta

from db.connection import execute_query, execute_write
from engine.cross_platform import compute_composite_score, save_scores
from dashboard.app_pages.backtests import (
    BACKTEST_TOPICS,
    COLORS,
    make_df,
    weekly_resample,
)


def get_snapshot_date_range():
    rows = execute_query(
        """
        SELECT MIN(snapshot_date) as min_date, MAX(snapshot_date) as max_date
        FROM signal_snapshot
        WHERE topic_id = ANY(%s)
        """,
        [list(BACKTEST_TOPICS.keys())],
    )
    if rows and rows[0]["min_date"]:
        return rows[0]["min_date"], rows[0]["max_date"]
    return date(2018, 1, 1), date.today()


def get_cached_scores(score_date):
    rows = execute_query(
        """
        SELECT topic_id, composite_score, composite_rank,
               google_trends_velocity, youtube_velocity, reddit_velocity,
               kindle_velocity, tiktok_velocity, platform_count,
               score_7d_change, score_30d_change
        FROM topic_score
        WHERE score_date = %s AND topic_id = ANY(%s)
        """,
        [score_date, list(BACKTEST_TOPICS.keys())],
    )
    return {r["topic_id"]: dict(r) for r in rows} if rows else {}


def compute_and_cache_scores(score_date):
    scores = []
    for topic_id in BACKTEST_TOPICS:
        try:
            score = compute_composite_score(topic_id, score_date)
            scores.append(score)
        except Exception:
            scores.append({
                "topic_id": topic_id,
                "score_date": score_date,
                "google_trends_velocity": 0,
                "youtube_velocity": 0,
                "reddit_velocity": 0,
                "kindle_velocity": 0,
                "tiktok_velocity": 0,
                "platform_count": 0,
                "platform_breadth_score": 0,
                "composite_score": 0,
                "composite_rank": None,
                "score_7d_change": None,
                "score_30d_change": None,
            })

    scores.sort(key=lambda s: s["composite_score"], reverse=True)
    for rank, score in enumerate(scores, start=1):
        score["composite_rank"] = rank

    save_scores(scores, score_date)
    return {s["topic_id"]: s for s in scores}


def inflection_context(meta, selected_date):
    inf = pd.to_datetime(meta["inflection_date"]).date()
    delta = (inf - selected_date).days
    if delta > 365:
        return f"{delta // 30} months before {meta['inflection'].split(' ', 1)[-1] if ' ' in meta['inflection'] else meta['inflection']}"
    if delta > 0:
        months = delta // 30
        if months > 0:
            return f"{months}mo before inflection"
        return f"{delta}d before inflection"
    if delta == 0:
        return "inflection day"
    months = abs(delta) // 30
    if months > 0:
        return f"{months}mo after inflection"
    return f"{abs(delta)}d after inflection"


def render_velocity_badges(score_data):
    sources = {
        "Google": score_data.get("google_trends_velocity", 0),
        "Reddit": score_data.get("reddit_velocity", 0),
        "Kindle": score_data.get("kindle_velocity", 0),
    }
    badges = []
    for name, velocity in sources.items():
        if velocity is not None and velocity > 25:
            color = (
                "#2ecc71" if velocity > 60
                else "#f39c12" if velocity > 40
                else "#95a5a6"
            )
            badges.append(
                f'<span style="background-color:{color};color:white;padding:2px 8px;'
                f'border-radius:12px;margin:2px;font-size:12px;">{name} {velocity:.0f}</span>'
            )
        else:
            badges.append(
                f'<span style="background-color:#ddd;color:#999;padding:2px 8px;'
                f'border-radius:12px;margin:2px;font-size:12px;">{name}</span>'
            )
    st.markdown(" ".join(badges), unsafe_allow_html=True)


def get_truncated_data(topic_id, source, metric_name, cutoff_date):
    rows = execute_query(
        """
        SELECT snapshot_date, metric_value
        FROM signal_snapshot
        WHERE topic_id = %s AND source = %s AND metric_name = %s
          AND snapshot_date <= %s
        ORDER BY snapshot_date ASC
        """,
        [topic_id, source, metric_name, cutoff_date],
    )
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([dict(r) for r in rows])
    df["snapshot_date"] = pd.to_datetime(df["snapshot_date"])
    df["metric_value"] = df["metric_value"].astype(float)
    return df.sort_values("snapshot_date")


def get_truncated_kindle_bsr(topic_id, cutoff_date):
    rows = execute_query(
        """
        SELECT snapshot_date, MIN(metric_value) as metric_value
        FROM signal_snapshot
        WHERE topic_id = %s AND source = 'kindle'
          AND metric_name LIKE 'bsr_%%'
          AND metric_name NOT LIKE '%%_cat_%%'
          AND snapshot_date <= %s
        GROUP BY snapshot_date
        ORDER BY snapshot_date ASC
        """,
        [topic_id, cutoff_date],
    )
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([dict(r) for r in rows])
    df["snapshot_date"] = pd.to_datetime(df["snapshot_date"])
    df["metric_value"] = df["metric_value"].astype(float)
    return df.sort_values("snapshot_date")


SOURCE_CONFIGS = [
    ("reddit", "posts_per_day_avg", "Reddit Mentions/Day", COLORS["broader"], False),
    ("reddit", "dedicated_posts_per_day", "Dedicated Sub Posts/Day", COLORS["dedicated"], False),
    ("google_trends", "interest_over_time", "Google Trends", COLORS["google"], False),
    ("wikipedia", "page_views", "Wikipedia Views/Day", COLORS["wikipedia"], False),
    ("ao3", "new_works", "AO3 New Works/Month", COLORS["ao3"], False),
    ("goodreads", "new_reviews_sampled", "Goodreads Reviews/Month", COLORS["goodreads"], False),
    ("tumblr", "posts_per_day", "Tumblr Posts/Day", COLORS["tumblr"], False),
    ("kindle", None, "Kindle BSR (lower=better)", COLORS["kindle"], True),
]


def render_topic_charts(topic_id, meta, cutoff_date):
    inf_date = pd.to_datetime(meta["inflection_date"])

    for source, metric, label, color, is_kindle in SOURCE_CONFIGS:
        if is_kindle:
            df = get_truncated_kindle_bsr(topic_id, cutoff_date)
        else:
            df = get_truncated_data(topic_id, source, metric, cutoff_date)

        if len(df) == 0:
            continue

        fig = go.Figure()

        if is_kindle:
            if len(df) > 14:
                plot_df = df.set_index("snapshot_date")[["metric_value"]].resample("W").mean().reset_index()
            else:
                plot_df = df
            fig.add_trace(go.Scatter(
                x=plot_df["snapshot_date"], y=plot_df["metric_value"],
                mode="lines", line=dict(color=color, width=2),
                fill="tozeroy", fillcolor=f"rgba{tuple(list(bytes.fromhex(color[1:])) + [0.08])}",
            ))
            fig.update_yaxes(title_text=label, autorange="reversed", type="log")
        else:
            if len(df) > 14:
                plot_df = df.set_index("snapshot_date")[["metric_value"]].resample("W").mean().reset_index()
            else:
                plot_df = df
            fig.add_trace(go.Scatter(
                x=plot_df["snapshot_date"], y=plot_df["metric_value"],
                mode="lines", line=dict(color=color, width=2),
                fill="tozeroy", fillcolor=f"rgba{tuple(list(bytes.fromhex(color[1:])) + [0.08])}",
            ))
            fig.update_yaxes(title_text=label)

        if inf_date <= pd.to_datetime(cutoff_date):
            fig.add_vline(x=meta["inflection_date"], line_dash="dash", line_color="#e74c3c")
            fig.add_annotation(
                x=meta["inflection_date"], y=1, yref="paper",
                text=meta["inflection"], showarrow=False,
                font=dict(color="#e74c3c", size=10), yshift=10,
            )

        fig.update_layout(
            height=200, margin=dict(l=0, r=0, t=25, b=0),
            showlegend=False,
            plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
        )
        st.plotly_chart(fig, width="stretch")


# --- Page ---

st.title("Time Machine")
st.caption(
    "Slide to any historical date to see how the 12 backtest topics would have ranked "
    "using only data available at that point. Useful for evaluating whether the scoring "
    "system would have flagged a topic before its inflection."
)

min_date, max_date = get_snapshot_date_range()

selected_date = st.slider(
    "Select date",
    min_value=min_date,
    max_value=max_date,
    value=max_date,
    format="YYYY-MM-DD",
)

cached = get_cached_scores(selected_date)
if len(cached) < len(BACKTEST_TOPICS):
    with st.spinner("Computing scores..."):
        cached = compute_and_cache_scores(selected_date)

ranked = sorted(cached.values(), key=lambda s: s["composite_score"], reverse=True)

st.markdown(f"### Rankings as of {selected_date}")

for rank_idx, score_data in enumerate(ranked, start=1):
    topic_id = score_data["topic_id"]
    meta = BACKTEST_TOPICS.get(topic_id)
    if not meta:
        continue

    composite = score_data["composite_score"]
    context = inflection_context(meta, selected_date)

    with st.expander(
        f"**#{rank_idx}** {meta['name']} ({meta['genre']}) -- Score: {composite:.1f} -- _{context}_",
        expanded=False,
    ):
        col1, col2 = st.columns([1, 2])
        with col1:
            st.metric("Composite Score", f"{composite:.1f}")
            change_7d = score_data.get("score_7d_change")
            if change_7d is not None:
                st.metric("7d Change", f"{change_7d:+.1f}")
            st.markdown(f"**Platforms active:** {score_data.get('platform_count', 0)}")
        with col2:
            render_velocity_badges(score_data)
            st.markdown(f"_{meta['inflection']}_")

        st.markdown("---")
        st.markdown("#### Signal History (truncated at selected date)")
        render_topic_charts(topic_id, meta, selected_date)
