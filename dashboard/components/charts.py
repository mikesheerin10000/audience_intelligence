import plotly.graph_objects as go
import plotly.express as px
import pandas as pd
import streamlit as st


def trend_line_chart(
    data: list[dict],
    x_col: str,
    y_col: str,
    title: str = "",
    color: str = "#3498db",
    height: int = 300,
):
    df = pd.DataFrame(data)
    if df.empty:
        st.info(f"No data available for {title}")
        return

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=df[x_col],
            y=df[y_col],
            mode="lines+markers",
            line=dict(color=color, width=2),
            marker=dict(size=4),
        )
    )
    fig.update_layout(
        title=title,
        height=height,
        margin=dict(l=40, r=20, t=40, b=40),
        xaxis_title="",
        yaxis_title="",
    )
    st.plotly_chart(fig, width="stretch")


def multi_line_chart(
    data: list[dict],
    x_col: str,
    y_cols: list[str],
    labels: dict = None,
    title: str = "",
    height: int = 350,
):
    df = pd.DataFrame(data)
    if df.empty:
        st.info(f"No data available for {title}")
        return

    fig = go.Figure()
    colors = ["#3498db", "#e74c3c", "#2ecc71", "#f39c12", "#9b59b6", "#1abc9c"]
    for i, col in enumerate(y_cols):
        if col in df.columns:
            label = labels.get(col, col) if labels else col
            fig.add_trace(
                go.Scatter(
                    x=df[x_col],
                    y=df[col],
                    mode="lines+markers",
                    name=label,
                    line=dict(color=colors[i % len(colors)], width=2),
                    marker=dict(size=4),
                )
            )
    fig.update_layout(
        title=title,
        height=height,
        margin=dict(l=40, r=20, t=40, b=40),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    st.plotly_chart(fig, width="stretch")


def velocity_radar_chart(velocities: dict, title: str = "Platform Velocity"):
    sources = list(velocities.keys())
    values = [velocities.get(s, 0) or 0 for s in sources]
    values.append(values[0])
    sources.append(sources[0])

    fig = go.Figure()
    fig.add_trace(
        go.Scatterpolar(
            r=values,
            theta=sources,
            fill="toself",
            line=dict(color="#3498db"),
            fillcolor="rgba(52, 152, 219, 0.2)",
        )
    )
    fig.update_layout(
        polar=dict(radialaxis=dict(visible=True, range=[0, 100])),
        title=title,
        height=350,
        margin=dict(l=60, r=60, t=40, b=40),
        showlegend=False,
    )
    st.plotly_chart(fig, width="stretch")


def score_distribution_chart(scores: list[dict], title: str = "Score Distribution"):
    df = pd.DataFrame(scores)
    if df.empty:
        return

    fig = px.histogram(df, x="composite_score", nbins=20, title=title)
    fig.update_layout(height=300, margin=dict(l=40, r=20, t=40, b=40))
    st.plotly_chart(fig, width="stretch")
