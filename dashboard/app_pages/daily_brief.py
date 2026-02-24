import streamlit as st
import pandas as pd
from datetime import date, timedelta

from db.connection import execute_query
from dashboard.components.alert_card import render_alerts_section
from dashboard.components.charts import trend_line_chart


METRIC_COLUMNS = {
    ("wikipedia", "page_views"): "Wiki views/day",
    ("reddit", "posts_per_day_avg"): "Reddit posts/day",
    ("google_trends", "interest_over_time"): "Google interest",
    ("ao3", "new_works"): "AO3 works/mo",
    ("goodreads", "new_reviews_sampled"): "GR reviews/mo",
    ("tumblr", "posts_per_day"): "Tumblr posts/day",
}


def get_latest_metrics():
    return execute_query("""
        SELECT DISTINCT ON (ss.topic_id, ss.source, ss.metric_name)
               ss.topic_id, t.display_name, ss.source, ss.metric_name,
               ss.metric_value, ss.snapshot_date
        FROM signal_snapshot ss
        JOIN topic t ON t.id = ss.topic_id
        WHERE t.status = 'active'
          AND ss.metric_name IN (
            'page_views', 'posts_per_day_avg', 'interest_over_time',
            'new_works', 'new_reviews_sampled', 'posts_per_day'
          )
        ORDER BY ss.topic_id, ss.source, ss.metric_name, ss.snapshot_date DESC
    """)


def get_prior_metrics():
    cutoff = date.today() - timedelta(days=14)
    target = date.today() - timedelta(days=7)
    return execute_query(
        """
        SELECT DISTINCT ON (ss.topic_id, ss.source, ss.metric_name)
               ss.topic_id, ss.source, ss.metric_name,
               ss.metric_value, ss.snapshot_date
        FROM signal_snapshot ss
        JOIN topic t ON t.id = ss.topic_id
        WHERE t.status = 'active'
          AND ss.metric_name IN (
            'page_views', 'posts_per_day_avg', 'interest_over_time',
            'new_works', 'new_reviews_sampled', 'posts_per_day'
          )
          AND ss.snapshot_date <= %s
          AND ss.snapshot_date >= %s
        ORDER BY ss.topic_id, ss.source, ss.metric_name, ss.snapshot_date DESC
    """,
        [target, cutoff],
    )


def get_kindle_bsr():
    return execute_query("""
        SELECT topic_id, MIN(metric_value) as best_bsr
        FROM signal_snapshot
        WHERE source = 'kindle' AND metric_name LIKE 'bsr_%%'
          AND metric_name NOT LIKE '%%_cat_%%'
          AND snapshot_date = (
              SELECT MAX(snapshot_date) FROM signal_snapshot WHERE source = 'kindle'
          )
        GROUP BY topic_id
    """)


def get_kindle_bsr_prior():
    return execute_query("""
        WITH latest AS (
            SELECT MAX(snapshot_date) as d FROM signal_snapshot WHERE source = 'kindle'
        )
        SELECT topic_id, MIN(metric_value) as best_bsr
        FROM signal_snapshot, latest
        WHERE source = 'kindle' AND metric_name LIKE 'bsr_%%'
          AND metric_name NOT LIKE '%%_cat_%%'
          AND snapshot_date <= latest.d - INTERVAL '7 days'
          AND snapshot_date >= latest.d - INTERVAL '14 days'
        GROUP BY topic_id
    """)


def get_active_topics():
    return execute_query(
        "SELECT id, display_name FROM topic WHERE status = 'active' ORDER BY display_name"
    )


def build_metric_alerts(latest_rows, prior_rows, kindle_now, kindle_prior):
    latest_map = {}
    for r in latest_rows:
        latest_map[(r["topic_id"], r["source"], r["metric_name"])] = r

    prior_map = {}
    for r in prior_rows:
        prior_map[(r["topic_id"], r["source"], r["metric_name"])] = r

    kindle_now_map = {r["topic_id"]: float(r["best_bsr"]) for r in kindle_now}
    kindle_prior_map = {r["topic_id"]: float(r["best_bsr"]) for r in kindle_prior}

    topic_names = {}
    for r in latest_rows:
        topic_names[r["topic_id"]] = r["display_name"]

    alerts = []
    alerted_topics = set()

    for key, curr in latest_map.items():
        tid, source, metric = key
        name = topic_names.get(tid, f"Topic {tid}")
        curr_val = (
            float(curr["metric_value"]) if curr["metric_value"] is not None else None
        )
        if curr_val is None or curr_val == 0:
            continue

        prev = prior_map.get(key)
        if prev and prev["metric_value"] is not None:
            prev_val = float(prev["metric_value"])
            if prev_val > 0 and curr_val / prev_val >= 2.0:
                col_label = METRIC_COLUMNS.get((source, metric), f"{source}/{metric}")
                alerts.append(
                    {
                        "type": "score_spike",
                        "topic_id": tid,
                        "headline": f"{name}: {col_label} {_fmt(curr_val)}, was {_fmt(prev_val)}",
                        "detail": f"{curr_val / prev_val:.1f}x increase over 7 days",
                    }
                )
                alerted_topics.add(tid)
        elif prev is None:
            col_label = METRIC_COLUMNS.get((source, metric), f"{source}/{metric}")
            alerts.append(
                {
                    "type": "new_platform",
                    "topic_id": tid,
                    "headline": f"{name}: new signal on {source.replace('_', ' ').title()}",
                    "detail": f"{col_label}: {_fmt(curr_val)}",
                }
            )
            alerted_topics.add(tid)

    breakouts = execute_query(
        """
        SELECT ss.topic_id, t.display_name
        FROM signal_snapshot ss
        JOIN topic t ON t.id = ss.topic_id
        WHERE ss.metric_name = 'breakout_flag'
          AND ss.source = 'google_trends'
          AND (ss.metric_value >= 1 OR ss.metadata->>'growth_label' = 'Breakout')
          AND ss.snapshot_date >= %s
          AND t.status = 'active'
    """,
        [date.today() - timedelta(days=7)],
    )
    for b in breakouts:
        alerts.append(
            {
                "type": "breakout",
                "topic_id": b["topic_id"],
                "headline": f"{b['display_name']}: Google Trends BREAKOUT",
                "detail": "Search interest flagged as breakout in the last 7 days",
            }
        )
        alerted_topics.add(b["topic_id"])

    try:
        kindle_alerts = execute_query(
            "SELECT a.topic_id, kb.title, a.bsr_current, a.bsr_30d_avg "
            "FROM kindle_bsr_alert a "
            "JOIN kindle_book kb ON kb.id = a.book_id "
            "WHERE a.status = 'new' AND a.topic_id IS NOT NULL"
        )
        for ka in kindle_alerts:
            tid = ka["topic_id"]
            name = topic_names.get(tid, ka["title"])
            alerts.append(
                {
                    "type": "score_spike",
                    "topic_id": tid,
                    "headline": f"{name}: Kindle BSR spike #{ka['bsr_current']:,}",
                    "detail": f"30-day avg was #{int(ka['bsr_30d_avg']):,}"
                    if ka["bsr_30d_avg"]
                    else "",
                }
            )
            alerted_topics.add(tid)
    except Exception:
        pass

    for tid, bsr_now in kindle_now_map.items():
        bsr_prev = kindle_prior_map.get(tid)
        if bsr_prev and bsr_prev > 0 and bsr_now < bsr_prev * 0.5:
            name = topic_names.get(tid, f"Topic {tid}")
            alerts.append(
                {
                    "type": "score_spike",
                    "topic_id": tid,
                    "headline": f"{name}: Kindle BSR improved to #{bsr_now:,.0f}",
                    "detail": f"Was #{bsr_prev:,.0f} a week ago ({(1 - bsr_now / bsr_prev) * 100:.0f}% improvement)",
                }
            )
            alerted_topics.add(tid)

    return alerts, alerted_topics


def _fmt(val):
    if val is None:
        return "-"
    if val >= 10000:
        return f"{val:,.0f}"
    if val >= 100:
        return f"{val:,.0f}"
    if val >= 1:
        return f"{val:.1f}"
    return f"{val:.2f}"


def build_topic_table(topics, latest_rows, prior_rows, kindle_now, kindle_prior):
    latest_map = {}
    for r in latest_rows:
        latest_map[(r["topic_id"], r["source"], r["metric_name"])] = r

    prior_map = {}
    for r in prior_rows:
        prior_map[(r["topic_id"], r["source"], r["metric_name"])] = r

    kindle_now_map = {r["topic_id"]: float(r["best_bsr"]) for r in kindle_now}
    kindle_prior_map = {r["topic_id"]: float(r["best_bsr"]) for r in kindle_prior}

    col_keys = list(METRIC_COLUMNS.keys()) + [("kindle", "bsr")]
    col_labels = list(METRIC_COLUMNS.values()) + ["Best Kindle BSR"]

    rows = []
    for t in topics:
        tid = t["id"]
        row = {"topic_id": tid, "Topic": t["display_name"]}
        for (src, metric), label in METRIC_COLUMNS.items():
            curr = latest_map.get((tid, src, metric))
            row[label] = (
                float(curr["metric_value"])
                if curr and curr["metric_value"] is not None
                else None
            )
        bsr = kindle_now_map.get(tid)
        row["Best Kindle BSR"] = bsr
        rows.append(row)

    df = pd.DataFrame(rows)
    if df.empty:
        return df, pd.DataFrame()

    prior_df_rows = []
    for t in topics:
        tid = t["id"]
        row = {"topic_id": tid}
        for (src, metric), label in METRIC_COLUMNS.items():
            prev = prior_map.get((tid, src, metric))
            row[label] = (
                float(prev["metric_value"])
                if prev and prev["metric_value"] is not None
                else None
            )
        bsr = kindle_prior_map.get(tid)
        row["Best Kindle BSR"] = bsr
        prior_df_rows.append(row)

    prior_df = pd.DataFrame(prior_df_rows)
    return df, prior_df


def style_wow_cell(curr_val, prev_val):
    if curr_val is None or prev_val is None or prev_val == 0:
        return ""
    ratio = curr_val / prev_val
    if ratio > 1.2:
        return "color: #155724; background-color: #d4edda"
    if ratio < 0.8:
        return "color: #721c24; background-color: #f8d7da"
    return ""


def get_sparkline_data(topic_id, source, metric_name, days=90):
    return execute_query(
        """
        SELECT snapshot_date, metric_value
        FROM signal_snapshot
        WHERE topic_id = %s AND source = %s AND metric_name = %s
          AND snapshot_date >= %s
        ORDER BY snapshot_date ASC
    """,
        [topic_id, source, metric_name, date.today() - timedelta(days=days)],
    )


# --- Page ---

st.title("Daily Brief")
st.caption("What changed since you last looked")

try:
    topics = get_active_topics()
    if not topics:
        st.warning(
            "No active topics found. Create topics from Kindle Discovery or Operations."
        )
        st.stop()

    latest_rows = get_latest_metrics()
    prior_rows = get_prior_metrics()
    kindle_now = get_kindle_bsr()
    kindle_prior = get_kindle_bsr_prior()

    # Section 1: Alerts
    alerts, alerted_topics = build_metric_alerts(
        latest_rows, prior_rows, kindle_now, kindle_prior
    )
    render_alerts_section(alerts)

    # Section 2: Tracked Topics Table
    st.subheader("Tracked Topics")
    df, prior_df = build_topic_table(
        topics, latest_rows, prior_rows, kindle_now, kindle_prior
    )

    if df.empty:
        st.info("No metric data yet. Run backfills from Operations to populate data.")
        st.stop()

    display_cols = list(METRIC_COLUMNS.values()) + ["Best Kindle BSR"]
    name_to_tid = dict(zip(df["Topic"], df["topic_id"]))

    def style_table(styler):
        for col in display_cols:
            if col == "Best Kindle BSR":
                styler = styler.format(
                    {col: lambda v: f"#{v:,.0f}" if pd.notna(v) and v > 0 else "-"}
                )
            else:
                styler = styler.format({col: lambda v: _fmt(v) if pd.notna(v) else "-"})
        if not prior_df.empty:
            for col in display_cols:

                def make_styler(c):
                    def _apply(s):
                        results = []
                        for topic_name in s.index:
                            curr = s[topic_name]
                            tid = name_to_tid.get(topic_name)
                            prior_row = (
                                prior_df[prior_df["topic_id"] == tid]
                                if tid is not None
                                else pd.DataFrame()
                            )
                            prev = (
                                prior_row[c].values[0]
                                if not prior_row.empty and c in prior_row.columns
                                else None
                            )
                            if (
                                c == "Best Kindle BSR"
                                and curr is not None
                                and prev is not None
                                and prev > 0
                            ):
                                ratio = prev / curr
                            elif curr is not None and prev is not None and prev > 0:
                                ratio = curr / prev
                            else:
                                ratio = None
                            if ratio is not None and ratio > 1.2:
                                results.append(
                                    "color: #155724; background-color: #d4edda"
                                )
                            elif ratio is not None and ratio < 0.8:
                                results.append(
                                    "color: #721c24; background-color: #f8d7da"
                                )
                            else:
                                results.append("")
                        return results

                    return _apply

                styler = styler.apply(make_styler(col), subset=[col])
        return styler

    display_df = df[["Topic"] + display_cols].copy()
    display_df = display_df.set_index("Topic")
    styled = style_table(display_df.style)
    st.dataframe(styled, width="stretch", height=min(len(df) * 40 + 40, 600))

    # Row click -> topic detail
    topic_options = {t["display_name"]: t["id"] for t in topics}
    selected_topic = st.selectbox(
        "Jump to topic detail",
        [""] + list(topic_options.keys()),
        index=0,
        key="daily_brief_topic_select",
    )
    if selected_topic:
        st.session_state["selected_topic_id"] = topic_options[selected_topic]
        st.switch_page("app_pages/topic_detail.py")

    # Section 3: Sparklines for alerted topics
    if alerted_topics:
        st.subheader("Metric Trends (Alerted Topics)")
        for tid in alerted_topics:
            name = next(
                (t["display_name"] for t in topics if t["id"] == tid), f"Topic {tid}"
            )
            with st.expander(name, expanded=False):
                cols = st.columns(3)
                col_idx = 0
                for (src, metric), label in METRIC_COLUMNS.items():
                    data = get_sparkline_data(tid, src, metric)
                    if data:
                        with cols[col_idx % 3]:
                            trend_line_chart(
                                [dict(r) for r in data],
                                x_col="snapshot_date",
                                y_col="metric_value",
                                title=label,
                                height=200,
                                key=f"spark_{tid}_{src}_{metric}",
                            )
                        col_idx += 1

except Exception as e:
    st.error(f"Database error: {e}")
    st.info("Make sure PostgreSQL is running and the schema is initialized.")
    st.page_link("app_pages/operations.py", label="Go to Operations", icon="🔧")
