import streamlit as st
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import pandas as pd
import numpy as np
from datetime import timedelta

from db.connection import execute_query


BACKTEST_TOPICS = {
    636: {
        "name": "Heated Rivalry",
        "genre": "M/M Romance",
        "inflection": "Show premiered Nov 2025",
        "inflection_date": "2025-11-28",
    },
    637: {
        "name": "Fourth Wing",
        "genre": "Fantasy/Romance",
        "inflection": "Amazon adaptation announced Oct 2023",
        "inflection_date": "2023-10-15",
        "start_date": "2022-09-01",
    },
    638: {
        "name": "ACOTAR",
        "genre": "Fantasy/Romance",
        "inflection": "Hulu announced Mar 2021",
        "inflection_date": "2021-03-01",
        "start_date": "2015-05-01",
    },
    639: {
        "name": "The Last of Us",
        "genre": "Gaming/TV",
        "inflection": "HBO show announced Mar 2020",
        "inflection_date": "2020-03-05",
    },
    640: {
        "name": "Daisy Jones & The Six",
        "genre": "Historical Fiction",
        "inflection": "Show premiered Mar 2023",
        "inflection_date": "2023-03-03",
    },
    641: {
        "name": "The Queen's Gambit",
        "genre": "Chess/Drama",
        "inflection": "Netflix miniseries Oct 2020",
        "inflection_date": "2020-10-23",
    },
    642: {
        "name": "The Witcher",
        "genre": "Fantasy/Gaming",
        "inflection": "Netflix series Dec 2019",
        "inflection_date": "2019-12-20",
    },
    643: {
        "name": "Salt Fat Acid Heat",
        "genre": "Food/Cooking",
        "inflection": "Netflix docuseries Oct 2018",
        "inflection_date": "2018-10-11",
    },
    644: {
        "name": "The Home Edit",
        "genre": "Home/Organization",
        "inflection": "Netflix show Sep 2020",
        "inflection_date": "2020-09-09",
    },
    645: {
        "name": "Virgin River",
        "genre": "Contemporary Romance",
        "inflection": "Netflix series Dec 2019",
        "inflection_date": "2019-12-06",
    },
    646: {
        "name": "It Ends With Us",
        "genre": "Contemporary Romance",
        "inflection": "Film released Aug 2024",
        "inflection_date": "2024-08-09",
    },
    647: {
        "name": "Bridgerton",
        "genre": "Historical Romance",
        "inflection": "Netflix series Dec 2020",
        "inflection_date": "2020-12-25",
    },
}

PERIOD_BUCKETS = [
    (360, None, ">12mo before"),
    (180, 360, "6-12mo before"),
    (90, 180, "3-6mo before"),
    (0, 90, "0-3mo before"),
    (-90, 0, "0-3mo after"),
    (None, -90, "3mo+ after"),
]

COLORS = {
    "dedicated": "#2ecc71",
    "broader": "#9b59b6",
    "google": "#e67e22",
    "wikipedia": "#3498db",
    "ao3": "#e91e63",
    "goodreads": "#8B4513",
    "kindle": "#FF9900",
    "tumblr": "#36465D",
}


def get_broader_timeline(topic_id):
    return execute_query(
        """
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
    """,
        [topic_id],
    )


def get_dedicated_timeline(topic_id):
    return execute_query(
        """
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
    """,
        [topic_id],
    )


def get_google_trends(topic_id):
    return execute_query(
        """
        SELECT snapshot_date, metric_value as interest
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'google_trends'
          AND metric_name = 'interest_over_time'
        ORDER BY snapshot_date ASC
    """,
        [topic_id],
    )


def get_wikipedia_views(topic_id):
    return execute_query(
        """
        SELECT snapshot_date, metric_value as views
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'wikipedia'
          AND metric_name = 'page_views'
        ORDER BY snapshot_date ASC
    """,
        [topic_id],
    )


def get_ao3_works(topic_id):
    return execute_query(
        """
        SELECT snapshot_date, metric_value as new_works
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'ao3'
          AND metric_name = 'new_works'
        ORDER BY snapshot_date ASC
    """,
        [topic_id],
    )


def get_goodreads_reviews(topic_id):
    return execute_query(
        """
        SELECT snapshot_date, metric_value as reviews
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'goodreads'
          AND metric_name = 'new_reviews_sampled'
        ORDER BY snapshot_date ASC
    """,
        [topic_id],
    )


def get_tumblr_posts(topic_id):
    return execute_query(
        """
        SELECT snapshot_date, metric_value as posts
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'tumblr'
          AND metric_name = 'posts_per_day'
        ORDER BY snapshot_date ASC
    """,
        [topic_id],
    )


def get_kindle_bsr(topic_id, category_id=None):
    if category_id:
        return execute_query(
            """
            SELECT snapshot_date, MIN(metric_value) as best_bsr
            FROM signal_snapshot
            WHERE topic_id = %s
              AND source = 'kindle'
              AND metric_name LIKE %s
            GROUP BY snapshot_date
            ORDER BY snapshot_date ASC
        """,
            [topic_id, f"%_cat_{category_id}"],
        )
    return execute_query(
        """
        SELECT snapshot_date, MIN(metric_value) as best_bsr
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'kindle'
          AND metric_name LIKE 'bsr_%%'
          AND metric_name NOT LIKE '%%_cat_%%'
        GROUP BY snapshot_date
        ORDER BY snapshot_date ASC
    """,
        [topic_id],
    )


def get_kindle_categories(topic_id):
    rows = execute_query(
        """
        SELECT DISTINCT metadata->>'category_id' as cat_id,
               metadata->>'category_name' as cat_name,
               COUNT(*) as n
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'kindle'
          AND metric_name LIKE '%%_cat_%%'
          AND metadata->>'category_id' IS NOT NULL
        GROUP BY metadata->>'category_id', metadata->>'category_name'
        ORDER BY n DESC
    """,
        [topic_id],
    )
    return rows


def get_goodreads_stats(topic_id):
    rows = execute_query(
        """
        SELECT metric_name, metric_value
        FROM signal_snapshot
        WHERE topic_id = %s
          AND source = 'goodreads'
          AND metric_name IN ('total_ratings', 'total_reviews', 'avg_rating')
        ORDER BY snapshot_date DESC
    """,
        [topic_id],
    )
    return {r["metric_name"]: r["metric_value"] for r in rows} if rows else {}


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
        return (df["snapshot_date"] >= inf - timedelta(days=hi)) & (
            df["snapshot_date"] < inf - timedelta(days=lo)
        )
    elif hi is None:
        return df["snapshot_date"] < inf - timedelta(days=lo)
    else:
        return df["snapshot_date"] >= inf - timedelta(days=abs(hi))


def compute_period_stats(datasets, inflection_date):
    inf = pd.to_datetime(inflection_date)
    rows = []
    for lo, hi, label in PERIOD_BUCKETS:
        row = {"Period": label}
        has_data = False
        for name, df, col in datasets:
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
    wiki_df = make_df(get_wikipedia_views(topic_id), "views")
    ao3_df = make_df(get_ao3_works(topic_id), "new_works")
    gr_stats = get_goodreads_stats(topic_id)
    gr_df = make_df(get_goodreads_reviews(topic_id), "reviews")
    kindle_df = make_df(get_kindle_bsr(topic_id), "best_bsr")
    tumblr_df = make_df(get_tumblr_posts(topic_id), "posts")

    if "start_date" in meta:
        cutoff = pd.to_datetime(meta["start_date"])
        for df in [
            ded_df,
            broader_df,
            gt_df,
            wiki_df,
            ao3_df,
            gr_df,
            kindle_df,
            tumblr_df,
        ]:
            if len(df) > 0:
                df.drop(df[df["snapshot_date"] < cutoff].index, inplace=True)

    has_ded = len(ded_df) > 0
    has_broader = len(broader_df) > 0
    has_gt = len(gt_df) > 0 and "interest" in gt_df.columns
    has_wiki = len(wiki_df) > 0 and "views" in wiki_df.columns
    has_ao3 = len(ao3_df) > 0 and "new_works" in ao3_df.columns
    has_gr = len(gr_df) > 0 and "reviews" in gr_df.columns
    has_kindle = len(kindle_df) > 0 and "best_bsr" in kindle_df.columns
    has_tumblr = len(tumblr_df) > 0 and "posts" in tumblr_df.columns

    if not any(
        [
            has_ded,
            has_broader,
            has_gt,
            has_wiki,
            has_ao3,
            has_gr,
            has_kindle,
            has_tumblr,
        ]
    ):
        st.warning(f"No data for {meta['name']}")
        return

    if gr_stats:
        cols = st.columns(3)
        ratings = gr_stats.get("total_ratings", 0)
        reviews = gr_stats.get("total_reviews", 0)
        avg = gr_stats.get("avg_rating", 0)
        cols[0].metric("Goodreads Ratings", f"{ratings:,.0f}")
        cols[1].metric("Text Reviews", f"{reviews:,.0f}")
        cols[2].metric("Avg Rating", f"{avg:.2f}")

    baselines = {}
    if has_ded:
        baselines["ded"] = compute_baseline(ded_df, meta["inflection_date"])
    if has_broader:
        baselines["broader"] = compute_baseline(broader_df, meta["inflection_date"])
    if has_gt:
        baselines["gt"] = compute_baseline(gt_df, meta["inflection_date"], "interest")
    if has_wiki:
        baselines["wiki"] = compute_baseline(wiki_df, meta["inflection_date"], "views")
    if has_ao3:
        baselines["ao3"] = compute_baseline(
            ao3_df, meta["inflection_date"], "new_works"
        )
    if has_gr:
        baselines["gr"] = compute_baseline(gr_df, meta["inflection_date"], "reviews")
    if has_kindle:
        baselines["kindle"] = compute_baseline(
            kindle_df, meta["inflection_date"], "best_bsr"
        )
    if has_tumblr:
        baselines["tumblr"] = compute_baseline(
            tumblr_df, meta["inflection_date"], "posts"
        )

    if has_ded and baselines.get("ded", 0) > 0:
        ded_df["multiple"] = ded_df["posts_per_day"] / baselines["ded"]
    if has_broader and baselines.get("broader", 0) > 0:
        broader_df["multiple"] = broader_df["posts_per_day"] / baselines["broader"]
    if has_gt and baselines.get("gt", 0) > 0:
        gt_df["multiple"] = gt_df["interest"] / baselines["gt"]
    if has_wiki and baselines.get("wiki", 0) > 0:
        wiki_df["multiple"] = wiki_df["views"] / baselines["wiki"]
    if has_ao3 and baselines.get("ao3", 0) > 0:
        ao3_df["multiple"] = ao3_df["new_works"] / baselines["ao3"]
    if has_gr and baselines.get("gr", 0) > 0:
        gr_df["multiple"] = gr_df["reviews"] / baselines["gr"]
    if has_kindle and baselines.get("kindle", 0) > 0:
        kindle_df["multiple"] = baselines["kindle"] / kindle_df["best_bsr"].clip(
            lower=1
        )
    if has_tumblr and baselines.get("tumblr", 0) > 0:
        tumblr_df["multiple"] = tumblr_df["posts"] / baselines["tumblr"]

    # Period stats table
    stat_datasets = []
    if has_ded:
        stat_datasets.append(("Ded. Posts/Day", ded_df, "posts_per_day"))
    if has_broader:
        stat_datasets.append(("Broader Posts/Day", broader_df, "posts_per_day"))
    if has_gt:
        stat_datasets.append(("Google Interest", gt_df, "interest"))
    if has_wiki:
        stat_datasets.append(("Wiki Views/Day", wiki_df, "views"))
    if has_ao3:
        stat_datasets.append(("AO3 Works/Mo", ao3_df, "new_works"))
    if has_gr:
        stat_datasets.append(("GR Reviews/Mo", gr_df, "reviews"))
    if has_kindle:
        stat_datasets.append(("Kindle Best BSR", kindle_df, "best_bsr"))
    if has_tumblr:
        stat_datasets.append(("Tumblr Posts/Day", tumblr_df, "posts"))

    period_stats = compute_period_stats(stat_datasets, meta["inflection_date"])
    if period_stats:
        ps_df = pd.DataFrame(period_stats)
        base_vals = {}
        for r in period_stats:
            if r["Period"] == ">12mo before":
                base_vals = {
                    k: v for k, v in r.items() if k != "Period" and v is not None
                }
                break
        if not base_vals and period_stats:
            base_vals = {
                k: v
                for k, v in period_stats[0].items()
                if k != "Period" and v is not None
            }

        for col_name, _, _ in stat_datasets:
            vs_col = col_name.split()[0] + " vs Base"
            base = base_vals.get(col_name)
            vs = []
            for r in period_stats:
                val = r.get(col_name)
                if val is not None and base and base > 0:
                    vs.append(f"{val / base:.1f}x")
                else:
                    vs.append("--")
            if any(v != "--" for v in vs):
                ps_df[vs_col] = vs

        ps_df = ps_df.dropna(axis=1, how="all")
        st.dataframe(ps_df, hide_index=True, width="stretch")

    zoomed = st.toggle("Zoom to inflection period", value=False, key=f"zoom_{topic_id}")

    # Build panels dynamically
    panels = []
    if has_ded:
        panels.append("dedicated")
    if has_broader:
        panels.append("broader")
    if has_gt:
        panels.append("google")
    if has_wiki:
        panels.append("wikipedia")
    if has_ao3:
        panels.append("ao3")
    if has_gr:
        panels.append("goodreads")
    if has_kindle:
        panels.append("kindle")
    if has_tumblr:
        panels.append("tumblr")
    panels.append("multiple")

    panel_count = len(panels)
    row_heights = [1.0 / panel_count] * panel_count

    fig = make_subplots(
        rows=panel_count,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.05,
        row_heights=row_heights,
    )

    row_idx = 1

    if has_ded:
        ded_weekly = weekly_resample(ded_df, "snapshot_date", ["posts_per_day"])
        fig.add_trace(
            go.Scatter(
                x=ded_weekly["snapshot_date"],
                y=ded_weekly["posts_per_day"],
                mode="lines",
                name="Dedicated sub posts/day",
                line=dict(color=COLORS["dedicated"], width=2),
                fill="tozeroy",
                fillcolor="rgba(46, 204, 113, 0.1)",
                hovertemplate="Date: %{x}<br>Dedicated SubReddit posts/day: %{y:.1f}<extra></extra>",
            ),
            row=row_idx,
            col=1,
        )
        fig.update_yaxes(title_text="Dedicated SubReddit Posts/Day", row=row_idx, col=1)
        row_idx += 1

    if has_broader:
        broader_weekly = weekly_resample(broader_df, "snapshot_date", ["posts_per_day"])
        fig.add_trace(
            go.Scatter(
                x=broader_weekly["snapshot_date"],
                y=broader_weekly["posts_per_day"],
                mode="lines",
                name="Broader mentions/day",
                line=dict(color=COLORS["broader"], width=2),
                fill="tozeroy",
                fillcolor="rgba(155, 89, 182, 0.1)",
                hovertemplate="Date: %{x}<br>Broader Subreddit posts/day: %{y:.2f}<extra></extra>",
            ),
            row=row_idx,
            col=1,
        )
        if baselines.get("broader", 0) > 0:
            fig.add_hline(
                y=baselines["broader"],
                row=row_idx,
                col=1,
                line_dash="dot",
                line_color="rgba(155, 89, 182, 0.4)",
                annotation_text=f"baseline ({baselines['broader']:.3f})",
                annotation_position="top left",
                annotation_font_size=10,
                annotation_font_color="rgba(155, 89, 182, 0.6)",
            )
        fig.update_yaxes(
            title_text="Broader Subreddit Mentions/Day",
            row=row_idx,
            col=1,
        )
        row_idx += 1

    if has_gt:
        fig.add_trace(
            go.Scatter(
                x=gt_df["snapshot_date"],
                y=gt_df["interest"],
                mode="lines",
                name="Google Trends",
                line=dict(color=COLORS["google"], width=2),
                fill="tozeroy",
                fillcolor="rgba(230, 126, 34, 0.08)",
                hovertemplate="Date: %{x}<br>Google Interest: %{y:.0f}<extra></extra>",
            ),
            row=row_idx,
            col=1,
        )
        fig.update_yaxes(title_text="Google Interest (0-100)", row=row_idx, col=1)
        row_idx += 1

    if has_wiki:
        wiki_weekly = weekly_resample(wiki_df, "snapshot_date", ["views"])
        fig.add_trace(
            go.Scatter(
                x=wiki_weekly["snapshot_date"],
                y=wiki_weekly["views"],
                mode="lines",
                name="Wikipedia views/day",
                line=dict(color=COLORS["wikipedia"], width=2),
                fill="tozeroy",
                fillcolor="rgba(52, 152, 219, 0.08)",
                hovertemplate="Date: %{x}<br>Wiki views/day: %{y:,.0f}<extra></extra>",
            ),
            row=row_idx,
            col=1,
        )
        fig.update_yaxes(title_text="Wikipedia Views/Day", row=row_idx, col=1)
        row_idx += 1

    if has_ao3:
        fig.add_trace(
            go.Scatter(
                x=ao3_df["snapshot_date"],
                y=ao3_df["new_works"],
                mode="lines+markers",
                name="AO3 new works/month",
                line=dict(color=COLORS["ao3"], width=2),
                marker=dict(size=4, color=COLORS["ao3"]),
                fill="tozeroy",
                fillcolor="rgba(233, 30, 99, 0.08)",
                hovertemplate="Date: %{x}<br>AO3 new works: %{y:,.0f}<extra></extra>",
            ),
            row=row_idx,
            col=1,
        )
        fig.update_yaxes(title_text="AO3 New Works/Month", row=row_idx, col=1)
        row_idx += 1

    if has_gr:
        fig.add_trace(
            go.Scatter(
                x=gr_df["snapshot_date"],
                y=gr_df["reviews"],
                mode="lines+markers",
                name="Goodreads reviews/month",
                line=dict(color=COLORS["goodreads"], width=2),
                marker=dict(size=4, color=COLORS["goodreads"]),
                fill="tozeroy",
                fillcolor="rgba(139, 69, 19, 0.08)",
                hovertemplate="Date: %{x}<br>GR reviews (sampled): %{y:,.0f}<extra></extra>",
            ),
            row=row_idx,
            col=1,
        )
        fig.update_yaxes(title_text="Goodreads Reviews/Mo", row=row_idx, col=1)
        row_idx += 1

    if has_kindle:
        kindle_weekly = weekly_resample(kindle_df, "snapshot_date", ["best_bsr"])
        fig.add_trace(
            go.Scatter(
                x=kindle_weekly["snapshot_date"],
                y=kindle_weekly["best_bsr"],
                mode="lines",
                name="Kindle BSR (best across editions)",
                line=dict(color=COLORS["kindle"], width=2),
                fill="tozeroy",
                fillcolor="rgba(255, 153, 0, 0.08)",
                hovertemplate="Date: %{x}<br>Best BSR: #%{y:,.0f}<extra></extra>",
            ),
            row=row_idx,
            col=1,
        )
        fig.update_yaxes(
            title_text="Kindle BSR (lower=better)",
            autorange="reversed",
            row=row_idx,
            col=1,
            type="log",
        )
        row_idx += 1

    if has_tumblr:
        tumblr_weekly = weekly_resample(tumblr_df, "snapshot_date", ["posts"])
        fig.add_trace(
            go.Scatter(
                x=tumblr_weekly["snapshot_date"],
                y=tumblr_weekly["posts"],
                mode="lines",
                name="Tumblr posts/day",
                line=dict(color=COLORS["tumblr"], width=2),
                fill="tozeroy",
                fillcolor="rgba(54, 70, 93, 0.08)",
                hovertemplate="Date: %{x}<br>Tumblr posts/day: %{y:.1f}<extra></extra>",
            ),
            row=row_idx,
            col=1,
        )
        fig.update_yaxes(title_text="Tumblr Posts/Day", row=row_idx, col=1)
        row_idx += 1

    # Combined multiples panel
    multi_row = row_idx
    if has_ded and "multiple" in ded_df.columns:
        ded_m = weekly_resample(ded_df, "snapshot_date", ["multiple"])
        fig.add_trace(
            go.Scatter(
                x=ded_m["snapshot_date"],
                y=ded_m["multiple"],
                mode="lines",
                name="Dedicated multiple",
                line=dict(color=COLORS["dedicated"], width=2.5),
                fill="tozeroy",
                fillcolor="rgba(46, 204, 113, 0.06)",
                hovertemplate="Date: %{x}<br>Dedicated: %{y:.1f}x baseline<extra></extra>",
            ),
            row=multi_row,
            col=1,
        )
    if has_broader and "multiple" in broader_df.columns:
        broader_m = weekly_resample(broader_df, "snapshot_date", ["multiple"])
        fig.add_trace(
            go.Scatter(
                x=broader_m["snapshot_date"],
                y=broader_m["multiple"],
                mode="lines",
                name="Broader multiple",
                line=dict(color=COLORS["broader"], width=2, dash="dot"),
                hovertemplate="Date: %{x}<br>Broader: %{y:.1f}x baseline<extra></extra>",
            ),
            row=multi_row,
            col=1,
        )
    if has_gt and "multiple" in gt_df.columns:
        fig.add_trace(
            go.Scatter(
                x=gt_df["snapshot_date"],
                y=gt_df["multiple"],
                mode="lines",
                name="Google multiple",
                line=dict(color=COLORS["google"], width=2, dash="dot"),
                hovertemplate="Date: %{x}<br>Google: %{y:.1f}x baseline<extra></extra>",
            ),
            row=multi_row,
            col=1,
        )
    if has_wiki and "multiple" in wiki_df.columns:
        wiki_m = weekly_resample(wiki_df, "snapshot_date", ["multiple"])
        fig.add_trace(
            go.Scatter(
                x=wiki_m["snapshot_date"],
                y=wiki_m["multiple"],
                mode="lines",
                name="Wikipedia multiple",
                line=dict(color=COLORS["wikipedia"], width=2, dash="dot"),
                hovertemplate="Date: %{x}<br>Wikipedia: %{y:.1f}x baseline<extra></extra>",
            ),
            row=multi_row,
            col=1,
        )
    if has_ao3 and "multiple" in ao3_df.columns:
        fig.add_trace(
            go.Scatter(
                x=ao3_df["snapshot_date"],
                y=ao3_df["multiple"],
                mode="lines+markers",
                name="AO3 multiple",
                line=dict(color=COLORS["ao3"], width=2, dash="dot"),
                marker=dict(size=3, color=COLORS["ao3"]),
                hovertemplate="Date: %{x}<br>AO3: %{y:.1f}x baseline<extra></extra>",
            ),
            row=multi_row,
            col=1,
        )
    if has_gr and "multiple" in gr_df.columns:
        fig.add_trace(
            go.Scatter(
                x=gr_df["snapshot_date"],
                y=gr_df["multiple"],
                mode="lines+markers",
                name="Goodreads multiple",
                line=dict(color=COLORS["goodreads"], width=2, dash="dot"),
                marker=dict(size=3, color=COLORS["goodreads"]),
                hovertemplate="Date: %{x}<br>Goodreads: %{y:.1f}x baseline<extra></extra>",
            ),
            row=multi_row,
            col=1,
        )
    if has_kindle and "multiple" in kindle_df.columns:
        kindle_m = weekly_resample(kindle_df, "snapshot_date", ["multiple"])
        fig.add_trace(
            go.Scatter(
                x=kindle_m["snapshot_date"],
                y=kindle_m["multiple"],
                mode="lines",
                name="Kindle BSR multiple",
                line=dict(color=COLORS["kindle"], width=2, dash="dot"),
                hovertemplate="Date: %{x}<br>Kindle BSR: %{y:.1f}x baseline (inverted)<extra></extra>",
            ),
            row=multi_row,
            col=1,
        )
    if has_tumblr and "multiple" in tumblr_df.columns:
        tumblr_m = weekly_resample(tumblr_df, "snapshot_date", ["multiple"])
        fig.add_trace(
            go.Scatter(
                x=tumblr_m["snapshot_date"],
                y=tumblr_m["multiple"],
                mode="lines",
                name="Tumblr multiple",
                line=dict(color=COLORS["tumblr"], width=2, dash="dot"),
                hovertemplate="Date: %{x}<br>Tumblr: %{y:.1f}x baseline<extra></extra>",
            ),
            row=multi_row,
            col=1,
        )
    fig.add_hline(
        y=1.0, row=multi_row, col=1, line_dash="dot", line_color="rgba(100,100,100,0.2)"
    )
    fig.update_yaxes(title_text="x Baseline", row=multi_row, col=1)

    # Inflection marker
    fig.add_vline(x=meta["inflection_date"], line_dash="dash", line_color="#e74c3c")
    fig.add_annotation(
        x=meta["inflection_date"],
        y=1,
        yref="paper",
        text=meta["inflection"],
        showarrow=False,
        font=dict(color="#e74c3c", size=10),
        yshift=10,
    )

    # Zoom
    all_dates = []
    for d in [ded_df, broader_df, gt_df, wiki_df, ao3_df, gr_df, kindle_df, tumblr_df]:
        if len(d) > 0:
            all_dates.extend(d["snapshot_date"].tolist())
    if all_dates:
        global_xmin, global_xmax = min(all_dates), max(all_dates)
    else:
        global_xmin, global_xmax = None, None
    if zoomed and all_dates:
        zoom_start, zoom_end = compute_zoom_range(meta, global_xmin, global_xmax)
        fig.update_xaxes(range=[zoom_start, zoom_end])

    fig.update_layout(
        height=160 * panel_count + 40,
        margin=dict(l=0, r=0, t=30, b=0),
        showlegend=False,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )

    st.plotly_chart(fig, width="stretch")

    # Kindle BSR by Category (separate chart)
    kindle_cats = get_kindle_categories(topic_id)
    if kindle_cats:
        st.markdown("#### Kindle BSR by Category")
        st.caption(
            "Lower rank = higher sales. Each line is the best rank across all editions for that category on a given day. "
            "Gaps are normal -- Keepa only records BSR when it changes, so low-activity periods have sparse data. "
            "Gaps may also appear when an edition was delisted and re-released under a new ASIN, or when Amazon reorganized categories."
        )

        # Deduplicate by name: keep the one with most data points
        seen_names = {}
        for r in kindle_cats:
            name = r["cat_name"]
            if name not in seen_names or int(r["n"]) > int(seen_names[name]["n"]):
                seen_names[name] = r
        deduped_cats = sorted(seen_names.values(), key=lambda x: -int(x["n"]))

        # Only show categories with >= 50 data points
        deduped_cats = [r for r in deduped_cats if int(r["n"]) >= 50]

        kindle_fig = go.Figure()
        for i, r in enumerate(deduped_cats):
            cat_df = make_df(get_kindle_bsr(topic_id, r["cat_id"]), "best_bsr")
            if len(cat_df) == 0:
                continue
            cat_weekly = weekly_resample(cat_df, "snapshot_date", ["best_bsr"])
            kindle_fig.add_trace(
                go.Scatter(
                    x=cat_weekly["snapshot_date"],
                    y=cat_weekly["best_bsr"],
                    mode="lines",
                    name=f"{r['cat_name']}",
                    line=dict(width=2),
                    hovertemplate=f"{r['cat_name']}<br>Date: %{{x}}<br>BSR: #%{{y:,.0f}}<extra></extra>",
                )
            )

        kindle_fig.add_vline(
            x=meta["inflection_date"], line_dash="dash", line_color="#e74c3c"
        )
        kindle_fig.add_annotation(
            x=meta["inflection_date"],
            y=1,
            yref="paper",
            text=meta["inflection"],
            showarrow=False,
            font=dict(color="#e74c3c", size=10),
            yshift=10,
        )

        kindle_fig.update_yaxes(
            title_text="Best Seller Rank (lower = better)",
            autorange="reversed",
            type="log",
        )
        kindle_fig.update_xaxes(title_text="")

        if zoomed and all_dates:
            kindle_fig.update_xaxes(range=[zoom_start, zoom_end])
        elif global_xmin is not None:
            kindle_fig.update_xaxes(range=[global_xmin, global_xmax])

        kindle_fig.update_layout(
            height=450,
            margin=dict(l=0, r=0, t=30, b=0),
            showlegend=True,
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
            plot_bgcolor="rgba(0,0,0,0)",
            paper_bgcolor="rgba(0,0,0,0)",
        )

        st.plotly_chart(kindle_fig, width="stretch")


st.title("Backtest Results")
st.caption(
    "Historical validation across 12 book-to-screen adaptations: "
    "did organic interest accelerate before the adaptation was announced?"
)

with st.expander("How it works"):
    st.markdown("""
**Cross-platform signal backtest**

For 12 known book-to-screen adaptations, we backfilled historical data from 8 independent sources
and checked whether organic interest accelerated *before* the adaptation was announced or premiered.
Each source writes daily metrics to the `signal_snapshot` table. The spike detector compares
7-day averages against 30-day and 90-day baselines to compute velocity scores (0-100).
The cross-platform scorer combines per-source velocities into a composite score, weighted by
source reliability and multiplied by platform breadth (signals appearing on more platforms
score higher).

**BSR spike detection backtest**

The Kindle BSR detector (`engine/bsr_detector.py`) identifies books with unusually rapid
sales rank improvement in Amazon subcategories:

1. **Ingest**: Keepa's `/bestsellers` endpoint returns the current top ASINs for a category.
   The `/product` endpoint returns each book's full BSR history (daily, going back years)
   across every subcategory it's been ranked in. All of this is stored in `kindle_ranking`.

2. **Detect**: For each book with 7+ days of BSR history in a subcategory, compare the
   7-day average BSR against the 30-day average. A spike requires both:
   - 50%+ BSR improvement (7d avg vs 30d avg, lower BSR = better)
   - 1.5x velocity ratio (30d avg / 7d avg)

3. **Classify**: Price history distinguishes organic spikes from promotional ones.
   If the price dropped >30% from the older average or fell below $1.00, the spike is
   flagged as "promo" rather than "organic."

4. **Backtest**: The script walks through time in weekly steps (e.g. 2021-01-01 to today),
   running detection at each step. Results are compared against known adaptation dates
   to measure detection lead time.

Run: `just bsr-backtest <category_id>` (requires `KEEPA_API_KEY`).
""")

st.markdown("""
For each IP, we measure up to eight independent signals over time:

1. **Dedicated sub activity** (green) -- posts/day in the IP's own subreddit
2. **Broader mentions** (purple) -- keyword mentions in genre communities (r/books, r/Fantasy, etc.)
3. **Google Trends** (orange) -- search interest (0-100 scale)
4. **Wikipedia page views** (blue) -- daily article views from Wikimedia API (data from Jul 2015)
5. **AO3 fanfiction** (pink) -- new works posted per month on Archive of Our Own
6. **Goodreads reviews** (brown) -- sampled text review dates per month (early fandom indicator for book IPs)
7. **Kindle BSR** (amber) -- Amazon Best Seller Rank via Keepa (lower rank = higher sales; y-axis inverted)
8. **Tumblr fandom activity** (slate) -- original posts per day for fandom tags via Tumblr API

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
    wiki_df = make_df(get_wikipedia_views(tid), "views")
    ao3_df = make_df(get_ao3_works(tid), "new_works")
    gr_df = make_df(get_goodreads_reviews(tid), "reviews")
    kindle_df = make_df(get_kindle_bsr(tid), "best_bsr")
    tumblr_df = make_df(get_tumblr_posts(tid), "posts")

    inf = pd.to_datetime(meta["inflection_date"])

    def peak_multiple(df, col, inflection):
        if len(df) == 0:
            return "--"
        baseline = compute_baseline(df, meta["inflection_date"], col)
        if baseline <= 0:
            return "--"
        pre = df[df["snapshot_date"] < inflection]
        if len(pre) == 0:
            return "--"
        return f"{pre[col].max() / baseline:.0f}x"

    def bsr_peak_multiple(df, inflection):
        if len(df) == 0:
            return "--"
        baseline = compute_baseline(df, meta["inflection_date"], "best_bsr")
        if baseline <= 0:
            return "--"
        pre = df[df["snapshot_date"] < inflection]
        if len(pre) == 0:
            return "--"
        best = pre["best_bsr"].min()
        if best <= 0:
            return "--"
        return f"{baseline / best:.0f}x"

    data_start = "--"
    all_starts = []
    for d in [ded_df, broader_df, wiki_df, ao3_df, kindle_df]:
        if len(d) > 0:
            all_starts.append(d["snapshot_date"].min())
    if all_starts:
        data_start = str(min(all_starts).date())

    row = {
        "Topic": meta["name"],
        "Data From": data_start,
        "Dedicated Peak": peak_multiple(ded_df, "posts_per_day", inf),
        "Broader Peak": peak_multiple(broader_df, "posts_per_day", inf),
    }

    if gt_rows:
        gt_df = make_df(gt_rows, "interest")
        row["Google Peak"] = peak_multiple(gt_df, "interest", inf)
    else:
        row["Google Peak"] = "--"

    row["Wiki Peak"] = peak_multiple(wiki_df, "views", inf)
    row["AO3 Peak"] = peak_multiple(ao3_df, "new_works", inf)
    row["GR Peak"] = peak_multiple(gr_df, "reviews", inf)
    row["Kindle BSR Peak"] = bsr_peak_multiple(kindle_df, inf)
    row["Tumblr Peak"] = peak_multiple(tumblr_df, "posts", inf)
    gr = get_goodreads_stats(tid)
    row["GR Ratings"] = f"{gr.get('total_ratings', 0):,.0f}" if gr else "--"
    row["Inflection"] = meta["inflection"]

    summary_rows.append(row)

if summary_rows:
    st.dataframe(pd.DataFrame(summary_rows), hide_index=True, width="stretch")

st.markdown("""
**Findings:**

- All IPs show elevated organic interest **before** their inflection point, visible
  across multiple independent signals (dedicated sub, broader mentions, Google Trends,
  Wikipedia, AO3 fanfiction, Kindle BSR).
- Cross-platform confirmation strengthens the signal. When Reddit activity, Google
  search interest, Wikipedia views, and fanfiction creation all rise together,
  it indicates genuine organic momentum.
- The dedicated sub signal (green) captures fandom formation directly -- when fans create
  and grow a community around the IP. This is the earliest and most specific signal.
- The broader mention signal (purple) captures when the IP spreads into mainstream genre
  discussion -- a later-stage but still pre-inflection indicator.
- Wikipedia views (blue) and AO3 fanfiction (pink) provide independent confirmation
  from outside Reddit, reducing the risk of single-platform bias.
- Goodreads review trajectory (brown) is a strong early indicator for book-based IPs --
  when review volume accelerates, a fandom is actively forming around the book.

**Data sources:**

- Dedicated sub data from Arctic Shift full-history dumps (no API caps).
- Broader mention data from Arctic Shift keyword-filtered scans where available,
  supplemented by Reddit search API for subs not yet downloaded.
- Google Trends via SerpAPI (weekly resolution).
- Wikipedia page views via Wikimedia REST API (daily resolution, from Jul 2015).
- AO3 fanfiction counts via works search (monthly resolution).
- Goodreads review timeline via sampled text review dates (monthly resolution).
- Goodreads total ratings, reviews, and avg rating (current snapshot).
- Kindle BSR (Best Seller Rank) via Keepa API (daily resolution, log scale, inverted axis).
- Tumblr fandom tag activity via Tumblr API v2 (daily resolution, original posts only).
""")
