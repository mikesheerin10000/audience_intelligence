import streamlit as st
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import pandas as pd
import numpy as np
from datetime import timedelta

from db.connection import execute_query


BACKTEST_TOPICS = {
    636: {"name": "Heated Rivalry", "genre": "M/M Romance", "inflection": "Show premiered Nov 2025", "inflection_date": "2025-11-28"},
    637: {"name": "Fourth Wing", "genre": "Fantasy/Romance", "inflection": "Amazon adaptation announced Oct 2023", "inflection_date": "2023-10-15"},
    638: {"name": "ACOTAR", "genre": "Fantasy/Romance", "inflection": "Hulu announced Mar 2021", "inflection_date": "2021-03-01"},
    639: {"name": "The Last of Us", "genre": "Gaming/TV", "inflection": "HBO show announced Mar 2020", "inflection_date": "2020-03-05"},
    640: {"name": "Daisy Jones & The Six", "genre": "Historical Fiction", "inflection": "Show premiered Mar 2023", "inflection_date": "2023-03-03"},
}

PERIOD_BUCKETS = [
    (360, None, ">12mo before"),
    (180, 360, "6-12mo before"),
    (90, 180, "3-6mo before"),
    (0, 90, "0-3mo before"),
    (-90, 0, "0-3mo after"),
    (None, -90, "3mo+ after"),
]


def get_broader_timeline(topic_id):
    return execute_query("""
        SELECT ss1.snapshot_date,
               ss1.metric_value as posts_per_day,
               COALESCE(ss2.metric_value, 0) as comments_per_post
        FROM signal_snapshot ss1
        LEFT JOIN signal_snapshot ss2
          ON ss1.topic_id = ss2.topic_id
          AND ss1.snapshot_date = ss2.snapshot_date
          AND ss2.source = 'reddit'
          AND ss2.metric_name = 'comments_per_post_avg'
        WHERE ss1.topic_id = %s
          AND ss1.source = 'reddit'
          AND ss1.metric_name = 'posts_per_day_avg'
        ORDER BY ss1.snapshot_date ASC
    """, [topic_id])


def get_dedicated_timeline(topic_id):
    return execute_query("""
        SELECT ss1.snapshot_date,
               ss1.metric_value as posts_per_day,
               COALESCE(ss2.metric_value, 0) as comments_per_post
        FROM signal_snapshot ss1
        LEFT JOIN signal_snapshot ss2
          ON ss1.topic_id = ss2.topic_id
          AND ss1.snapshot_date = ss2.snapshot_date
          AND ss2.source = 'reddit'
          AND ss2.metric_name = 'dedicated_comments_per_post'
        WHERE ss1.topic_id = %s
          AND ss1.source = 'reddit'
          AND ss1.metric_name = 'dedicated_posts_per_day'
        ORDER BY ss1.snapshot_date ASC
    """, [topic_id])


def get_google_trends(topic_id):
    return execute_query("""
        SELECT snapshot_date, metric_value as interest
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'google_trends'
          AND metric_name = 'interest_over_time'
        ORDER BY snapshot_date ASC
    """, [topic_id])


def make_df(rows, value_col="posts_per_day"):
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([dict(r) for r in rows])
    df["snapshot_date"] = pd.to_datetime(df["snapshot_date"])
    for col in [value_col, "comments_per_post"]:
        if col in df.columns:
            df[col] = df[col].astype(float)
    return df.sort_values("snapshot_date")


def bucket_mask(df, inf, lo, hi):
    if lo is not None and hi is not None:
        return (df["snapshot_date"] >= inf - timedelta(days=hi)) & (df["snapshot_date"] < inf - timedelta(days=lo))
    elif hi is None:
        return df["snapshot_date"] < inf - timedelta(days=lo)
    else:
        return df["snapshot_date"] >= inf - timedelta(days=abs(hi))


def compute_period_stats(ded_df, broader_df, gt_df, inflection_date):
    inf = pd.to_datetime(inflection_date)
    rows = []
    for lo, hi, label in PERIOD_BUCKETS:
        row = {"Period": label}
        has_data = False

        for name, df, col in [("Dedicated Posts/Day", ded_df, "posts_per_day"),
                               ("Broader Posts/Day", broader_df, "posts_per_day"),
                               ("Google Interest", gt_df, "interest")]:
            if len(df) == 0:
                row[name] = None
                continue
            mask = bucket_mask(df, inf, lo, hi)
            chunk = df[mask]
            if len(chunk) > 0:
                row[name] = round(chunk[col].mean(), 3)
                has_data = True
            else:
                row[name] = None

        if has_data:
            rows.append(row)
    return rows


def compute_baseline(df, inflection_date, col="posts_per_day"):
    if len(df) == 0:
        return 0
    inf = pd.to_datetime(inflection_date)
    early = df[df["snapshot_date"] < inf - timedelta(days=360)]
    if len(early) >= 30:
        return early[col].mean()
    pre = df[df["snapshot_date"] < inf - timedelta(days=90)]
    if len(pre) >= 30:
        return pre[col].quantile(0.25)
    return df[col].quantile(0.1)


def weekly_resample(df, date_col, value_cols):
    return df.set_index(date_col)[value_cols].resample("W").mean().reset_index()


def compute_zoom_range(meta, data_start, data_end):
    inflection = pd.to_datetime(meta["inflection_date"])
    earliest = inflection - timedelta(days=540)
    zoom_start = max(earliest, data_start)
    zoom_end = min(inflection + timedelta(days=180), data_end)
    return zoom_start, zoom_end


def render_topic(topic_id, meta):
    ded_df = make_df(get_dedicated_timeline(topic_id))
    broader_df = make_df(get_broader_timeline(topic_id))
    gt_df = make_df(get_google_trends(topic_id), "interest")

    has_ded = len(ded_df) > 0
    has_broader = len(broader_df) > 0
    has_gt = len(gt_df) > 0 and "interest" in gt_df.columns

    if not has_ded and not has_broader and not has_gt:
        st.warning(f"No data for {meta['name']}")
        return

    ded_baseline = compute_baseline(ded_df, meta["inflection_date"]) if has_ded else 0
    broader_baseline = compute_baseline(broader_df, meta["inflection_date"]) if has_broader else 0
    gt_baseline = compute_baseline(gt_df, meta["inflection_date"], "interest") if has_gt else 0

    if has_ded and ded_baseline > 0:
        ded_df["multiple"] = ded_df["posts_per_day"] / ded_baseline
    if has_broader and broader_baseline > 0:
        broader_df["multiple"] = broader_df["posts_per_day"] / broader_baseline
    if has_gt and gt_baseline > 0:
        gt_df["multiple"] = gt_df["interest"] / gt_baseline

    # Period stats table
    period_stats = compute_period_stats(ded_df, broader_df, gt_df, meta["inflection_date"])
    if period_stats:
        ps_df = pd.DataFrame(period_stats)
        base_vals = {}
        for r in period_stats:
            if r["Period"] == ">12mo before":
                base_vals = {k: v for k, v in r.items() if k != "Period" and v is not None}
                break
        if not base_vals and period_stats:
            base_vals = {k: v for k, v in period_stats[0].items() if k != "Period" and v is not None}

        for col in ["Dedicated Posts/Day", "Broader Posts/Day", "Google Interest"]:
            vs_col = col.split()[0] + " vs Base"
            base = base_vals.get(col)
            vs = []
            for r in period_stats:
                val = r.get(col)
                if val is not None and base and base > 0:
                    vs.append(f"{val / base:.1f}x")
                else:
                    vs.append("--")
            if any(v != "--" for v in vs):
                ps_df[vs_col] = vs

        # Drop all-None columns
        ps_df = ps_df.dropna(axis=1, how="all")
        st.dataframe(ps_df, hide_index=True, width="stretch")

    zoomed = st.toggle("Zoom to inflection period", value=True, key=f"zoom_{topic_id}")

    # Build panels dynamically
    panels = []
    if has_ded:
        panels.append("dedicated")
    if has_broader:
        panels.append("broader")
    if has_gt:
        panels.append("google")
    panels.append("multiple")

    panel_count = len(panels)
    heights = {
        1: [1.0],
        2: [0.5, 0.5],
        3: [0.33, 0.33, 0.34],
        4: [0.25, 0.25, 0.2, 0.3],
    }

    fig = make_subplots(
        rows=panel_count, cols=1,
        shared_xaxes=True,
        vertical_spacing=0.06,
        row_heights=heights[panel_count],
    )

    row_idx = 1

    if has_ded:
        ded_weekly = weekly_resample(ded_df, "snapshot_date", ["posts_per_day"])
        fig.add_trace(go.Scatter(
            x=ded_weekly["snapshot_date"], y=ded_weekly["posts_per_day"],
            mode="lines", name="Dedicated sub posts/day",
            line=dict(color="#2ecc71", width=2),
            fill="tozeroy", fillcolor="rgba(46, 204, 113, 0.1)",
            hovertemplate="Date: %{x}<br>Dedicated posts/day: %{y:.1f}<extra></extra>",
        ), row=row_idx, col=1)
        fig.update_yaxes(title_text="Dedicated Posts/Day", row=row_idx, col=1)
        row_idx += 1

    if has_broader:
        broader_weekly = weekly_resample(broader_df, "snapshot_date", ["posts_per_day"])
        fig.add_trace(go.Scatter(
            x=broader_weekly["snapshot_date"], y=broader_weekly["posts_per_day"],
            mode="lines", name="Broader mentions/day",
            line=dict(color="#9b59b6", width=2),
            fill="tozeroy", fillcolor="rgba(155, 89, 182, 0.1)",
            hovertemplate="Date: %{x}<br>Broader posts/day: %{y:.2f}<extra></extra>",
        ), row=row_idx, col=1)
        if broader_baseline > 0:
            fig.add_hline(
                y=broader_baseline, row=row_idx, col=1,
                line_dash="dot", line_color="rgba(155, 89, 182, 0.4)",
                annotation_text=f"baseline ({broader_baseline:.3f})",
                annotation_position="top left",
                annotation_font_size=10,
                annotation_font_color="rgba(155, 89, 182, 0.6)",
            )
        fig.update_yaxes(title_text="Broader Mentions/Day", row=row_idx, col=1)
        row_idx += 1

    if has_gt:
        fig.add_trace(go.Scatter(
            x=gt_df["snapshot_date"], y=gt_df["interest"],
            mode="lines", name="Google Trends",
            line=dict(color="#e67e22", width=2),
            fill="tozeroy", fillcolor="rgba(230, 126, 34, 0.08)",
            hovertemplate="Date: %{x}<br>Google Interest: %{y:.0f}<extra></extra>",
        ), row=row_idx, col=1)
        fig.update_yaxes(title_text="Google Interest (0-100)", row=row_idx, col=1)
        row_idx += 1

    # Combined multiples panel
    multi_row = row_idx
    if has_ded and "multiple" in ded_df.columns:
        ded_m = weekly_resample(ded_df, "snapshot_date", ["multiple"])
        fig.add_trace(go.Scatter(
            x=ded_m["snapshot_date"], y=ded_m["multiple"],
            mode="lines", name="Dedicated multiple",
            line=dict(color="#2ecc71", width=2.5),
            fill="tozeroy", fillcolor="rgba(46, 204, 113, 0.06)",
            hovertemplate="Date: %{x}<br>Dedicated: %{y:.1f}x baseline<extra></extra>",
        ), row=multi_row, col=1)
    if has_broader and "multiple" in broader_df.columns:
        broader_m = weekly_resample(broader_df, "snapshot_date", ["multiple"])
        fig.add_trace(go.Scatter(
            x=broader_m["snapshot_date"], y=broader_m["multiple"],
            mode="lines", name="Broader multiple",
            line=dict(color="#9b59b6", width=2, dash="dot"),
            hovertemplate="Date: %{x}<br>Broader: %{y:.1f}x baseline<extra></extra>",
        ), row=multi_row, col=1)
    if has_gt and "multiple" in gt_df.columns:
        fig.add_trace(go.Scatter(
            x=gt_df["snapshot_date"], y=gt_df["multiple"],
            mode="lines", name="Google multiple",
            line=dict(color="#e67e22", width=2, dash="dot"),
            hovertemplate="Date: %{x}<br>Google: %{y:.1f}x baseline<extra></extra>",
        ), row=multi_row, col=1)
    fig.add_hline(y=1.0, row=multi_row, col=1, line_dash="dot", line_color="rgba(100,100,100,0.2)")
    fig.update_yaxes(title_text="x Baseline", row=multi_row, col=1)

    # Inflection marker
    fig.add_vline(x=meta["inflection_date"], line_dash="dash", line_color="#e74c3c")
    fig.add_annotation(
        x=meta["inflection_date"], y=1, yref="paper",
        text=meta["inflection"], showarrow=False,
        font=dict(color="#e74c3c", size=10), yshift=10,
    )

    # Zoom
    all_dates = []
    for d in [ded_df, broader_df, gt_df]:
        if len(d) > 0:
            all_dates.extend(d["snapshot_date"].tolist())
    if zoomed and all_dates:
        zoom_start, zoom_end = compute_zoom_range(meta, min(all_dates), max(all_dates))
        fig.update_xaxes(range=[zoom_start, zoom_end])

    fig.update_layout(
        height=180 * panel_count + 40,
        margin=dict(l=0, r=0, t=30, b=0),
        showlegend=False,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )

    st.plotly_chart(fig, width="stretch")


st.title("Backtest Results")
st.caption("Historical validation: did organic interest accelerate before the known inflection point?")

st.markdown("""
For each IP, we measure up to three independent signals over time:

1. **Dedicated sub activity** (green) -- posts/day in the IP's own subreddit (r/thelastofus, r/fourthwing, etc.)
2. **Broader mentions** (purple) -- keyword mentions in genre communities (r/books, r/Fantasy, r/gaming, etc.)
3. **Google Trends** (orange) -- search interest (0-100 scale)

The bottom panel overlays all available signals as **multiples of their early baseline**,
showing cross-platform confirmation of when organic interest accelerated.
""")

for tid, meta in BACKTEST_TOPICS.items():
    with st.expander(f"{meta['name']} ({meta['genre']})", expanded=False):
        render_topic(tid, meta)

st.markdown("---")
st.markdown("### Cross-Topic Summary")

summary_rows = []
for tid, meta in BACKTEST_TOPICS.items():
    ded_df = make_df(get_dedicated_timeline(tid))
    broader_df = make_df(get_broader_timeline(tid))
    gt_rows = get_google_trends(tid)

    inf = pd.to_datetime(meta["inflection_date"])

    ded_baseline = compute_baseline(ded_df, meta["inflection_date"]) if len(ded_df) > 0 else 0
    broader_baseline = compute_baseline(broader_df, meta["inflection_date"]) if len(broader_df) > 0 else 0

    ded_peak = "--"
    if len(ded_df) > 0 and ded_baseline > 0:
        pre = ded_df[ded_df["snapshot_date"] < inf]
        if len(pre) > 0:
            ded_peak = f"{pre['posts_per_day'].max() / ded_baseline:.0f}x"

    broader_peak = "--"
    if len(broader_df) > 0 and broader_baseline > 0:
        pre = broader_df[broader_df["snapshot_date"] < inf]
        if len(pre) > 0:
            broader_peak = f"{pre['posts_per_day'].max() / broader_baseline:.0f}x"

    gt_peak = "--"
    if gt_rows:
        gt_df = make_df(gt_rows, "interest")
        gt_baseline = compute_baseline(gt_df, meta["inflection_date"], "interest")
        pre = gt_df[gt_df["snapshot_date"] < inf]
        if len(pre) > 0 and gt_baseline > 0:
            gt_peak = f"{pre['interest'].max() / gt_baseline:.0f}x"

    data_start = "--"
    all_starts = []
    if len(ded_df) > 0:
        all_starts.append(ded_df["snapshot_date"].min())
    if len(broader_df) > 0:
        all_starts.append(broader_df["snapshot_date"].min())
    if all_starts:
        data_start = str(min(all_starts).date())

    summary_rows.append({
        "Topic": meta["name"],
        "Data From": data_start,
        "Dedicated Peak": ded_peak,
        "Broader Peak": broader_peak,
        "Google Peak": gt_peak,
        "Inflection": meta["inflection"],
    })

if summary_rows:
    st.dataframe(pd.DataFrame(summary_rows), hide_index=True, width="stretch")

st.markdown("""
**Findings:**

- All 5 IPs show elevated organic interest **before** their inflection point, visible
  across multiple independent signals (dedicated sub, broader mentions, Google Trends).
- Cross-platform confirmation strengthens the signal. Both Reddit activity and Google
  search interest rising together indicates genuine organic momentum.
- The dedicated sub signal (green) captures fandom formation directly -- when fans create
  and grow a community around the IP. This is the earliest and most specific signal.
- The broader mention signal (purple) captures when the IP spreads into mainstream genre
  discussion -- a later-stage but still pre-inflection indicator.

**Data sources:**

- Dedicated sub data from Arctic Shift full-history dumps (no API caps).
- Broader mention data from Arctic Shift keyword-filtered scans where available,
  supplemented by Reddit search API for subs not yet downloaded.
- Google Trends via SerpAPI (weekly resolution).
""")
