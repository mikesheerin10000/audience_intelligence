import plotly.graph_objects as go
import pandas as pd
import streamlit as st


def trend_line_chart(
    data: list[dict],
    x_col: str,
    y_col: str,
    title: str = "",
    color: str = "#3498db",
    height: int = 300,
    key: str = None,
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
    st.plotly_chart(fig, width="stretch", key=key)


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
