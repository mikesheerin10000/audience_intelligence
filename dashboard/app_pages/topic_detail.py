import subprocess
import sys

import streamlit as st
from datetime import date, timedelta

from db.connection import execute_query, execute_write
from dashboard.components.charts import trend_line_chart, multi_line_chart


def get_topic(topic_id):
    rows = execute_query("SELECT * FROM topic WHERE id = %s", [topic_id])
    return dict(rows[0]) if rows else None


def get_latest_score(topic_id):
    rows = execute_query("""
        SELECT * FROM topic_score
        WHERE topic_id = %s
        ORDER BY score_date DESC LIMIT 1
    """, [topic_id])
    return dict(rows[0]) if rows else None


def get_data_range(topic_id):
    rows = execute_query("""
        SELECT MIN(snapshot_date) as min_date, MAX(snapshot_date) as max_date
        FROM signal_snapshot WHERE topic_id = %s
    """, [topic_id])
    if rows and rows[0]["min_date"]:
        return rows[0]["min_date"], rows[0]["max_date"]
    return date.today() - timedelta(days=90), date.today()


def get_score_history(topic_id, days=90):
    return execute_query("""
        SELECT score_date, composite_score, google_trends_velocity,
               reddit_velocity, kindle_velocity, platform_count
        FROM topic_score
        WHERE topic_id = %s AND score_date >= %s
        ORDER BY score_date ASC
    """, [topic_id, date.today() - timedelta(days=days)])


def get_signal_history(topic_id, source, days=90):
    return execute_query("""
        SELECT snapshot_date, metric_name, metric_value
        FROM signal_snapshot
        WHERE topic_id = %s AND source = %s AND snapshot_date >= %s
        ORDER BY snapshot_date ASC
    """, [topic_id, source, date.today() - timedelta(days=days)])


def get_latest_signals(topic_id):
    return execute_query("""
        SELECT source, metric_name, metric_value, metadata, snapshot_date
        FROM signal_snapshot
        WHERE topic_id = %s
          AND snapshot_date = (
              SELECT MAX(snapshot_date) FROM signal_snapshot WHERE topic_id = %s
          )
        ORDER BY source, metric_name
    """, [topic_id, topic_id])


def get_reddit_communities(topic_id):
    return execute_query("""
        SELECT rc.subreddit, rs.subscribers, rs.active_users,
               rs.posts_24h, rs.comments_24h, rs.avg_post_score, rs.snapshot_date
        FROM reddit_community rc
        LEFT JOIN LATERAL (
            SELECT * FROM reddit_snapshot
            WHERE community_id = rc.id
            ORDER BY snapshot_date DESC LIMIT 1
        ) rs ON TRUE
        WHERE rc.topic_id = %s AND rc.tracked = TRUE
        ORDER BY rs.subscribers DESC NULLS LAST
    """, [topic_id])


def get_reddit_community_history(topic_id, days=90):
    return execute_query("""
        SELECT rc.subreddit, rs.snapshot_date, rs.subscribers,
               rs.active_users, rs.posts_24h, rs.comments_24h
        FROM reddit_community rc
        JOIN reddit_snapshot rs ON rs.community_id = rc.id
        WHERE rc.topic_id = %s AND rs.snapshot_date >= %s
        ORDER BY rc.subreddit, rs.snapshot_date ASC
    """, [topic_id, date.today() - timedelta(days=days)])


def get_kindle_categories(topic_id):
    return execute_query("""
        SELECT kc.category_name, kc.amazon_node_id
        FROM kindle_category kc
        WHERE kc.topic_id = %s AND kc.tracked = TRUE
    """, [topic_id])


def get_fandom_profile(topic_id):
    rows = execute_query("""
        SELECT profile_json, generated_at, model_used
        FROM fandom_profile WHERE topic_id = %s
    """, [topic_id])
    return dict(rows[0]) if rows else None


def get_adaptation_signals(topic_id):
    return execute_query("""
        SELECT * FROM adaptation_signal
        WHERE topic_id = %s
        ORDER BY published_date DESC
    """, [topic_id])

def get_watchlist_state(topic_id):
    try:
        rows = execute_query(
            "SELECT is_active FROM topic_watchlist WHERE topic_id = %s",
            [topic_id],
        )
        if not rows:
            return False
        return bool(rows[0].get("is_active"))
    except Exception:
        return False


def set_watchlist_state(topic_id, active: bool):
    try:
        if active:
            execute_write(
                """
                INSERT INTO topic_watchlist (topic_id, is_active, added_at)
                VALUES (%s, TRUE, NOW())
                ON CONFLICT (topic_id) DO UPDATE
                SET is_active = TRUE
                """,
                [topic_id],
            )
        else:
            execute_write(
                "UPDATE topic_watchlist SET is_active = FALSE WHERE topic_id = %s",
                [topic_id],
            )
    except Exception:
        pass


def touch_watchlist_seen(topic_id):
    try:
        rows = execute_query(
            "SELECT MAX(snapshot_date) as d FROM signal_snapshot WHERE topic_id = %s",
            [topic_id],
        )
        d = rows[0]["d"] if rows and rows[0].get("d") else None
        execute_write(
            """
            UPDATE topic_watchlist
            SET last_seen_snapshot_date = %s,
                last_seen_at = NOW()
            WHERE topic_id = %s AND is_active = TRUE
            """,
            [d, topic_id],
        )
    except Exception:
        pass


# --- Page starts ---

topic_id = st.query_params.get("topic_id")
if not topic_id and "selected_topic_id" in st.session_state:
    topic_id = st.session_state["selected_topic_id"]

if not topic_id:
    st.warning("No topic selected. Pick a topic from the Daily Brief to see its details.")
    st.page_link("app_pages/daily_brief.py", label="Go to Daily Brief", icon="📋")
    st.stop()

topic_id = int(topic_id)

try:
    topic = get_topic(topic_id)
    if not topic:
        st.error(f"Topic {topic_id} not found")
        st.stop()

    header_left, header_right = st.columns([4, 1])
    with header_left:
        st.title(topic["display_name"])
        st.page_link("app_pages/daily_brief.py", label="\u2190 Daily Brief")

    with header_right:
        on_watchlist = get_watchlist_state(topic_id)
        btn_label = "Unwatch" if on_watchlist else "Watch"
        btn_help = (
            "Remove from your Daily Brief watchlist"
            if on_watchlist
            else "Add to your Daily Brief watchlist"
        )
        if st.button(btn_label, key="watch_toggle", help=btn_help, use_container_width=True):
            set_watchlist_state(topic_id, not on_watchlist)
            st.rerun()

    tags = []
    if topic.get("category"):
        tags.append(f"`{topic['category']}`")
    if topic.get("status"):
        tags.append(f"*{topic['status']}*")
    if topic.get("aliases"):
        tags.append(f"Aliases: {', '.join(topic['aliases'])}")
    tags.append(f"`ID: {topic_id}`")
    st.markdown(" | ".join(tags))

    # Guided next-steps banner
    source_config = topic.get("source_config") or {}
    has_signals = bool(execute_query(
        "SELECT 1 FROM signal_snapshot WHERE topic_id = %s LIMIT 1", [topic_id]
    ))
    touch_watchlist_seen(topic_id)

    with st.expander("How does this work?", expanded=False):
        st.markdown(
            "**Sources** are external platforms (Wikipedia, AO3, Goodreads, Reddit, etc.) "
            "where we track signals for this topic.\n\n"
            "- **Resolve Sources** uses an LLM to find the right identifiers on each platform "
            "(e.g. the correct Wikipedia article, AO3 fandom tag, Goodreads book ID).\n"
            "- **Investigate** pulls data from all configured sources and computes a composite score.\n\n"
            "For a new topic, click **Set Up & Investigate** to do both steps at once."
        )

    if not source_config and not has_signals:
        st.warning("New topic -- click **Set Up & Investigate** below to auto-detect sources and pull initial data.")

    setup_clicked = st.button("Set Up & Investigate", type="primary", key="setup_btn",
                               help="Resolve source identifiers then pull data from all sources")

    if setup_clicked:
        with st.status("Step 1/2: Resolving source identifiers...", expanded=True) as status:
            proc = subprocess.Popen(
                [sys.executable, "-m", "scripts.resolve_sources", str(topic_id)],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1,
            )
            for line in proc.stdout:
                line = line.rstrip()
                if "RESOLVED" in line or "MISSING" in line or "EXISTING" in line or "===" in line or "Stored" in line or "Claude" in line or "OK" in line or "NOT FOUND" in line:
                    st.text(line.split("] ", 1)[-1] if "] " in line else line)
            proc.wait()
            resolve_ok = proc.returncode == 0
            if resolve_ok:
                status.update(label="Step 1/2: Sources resolved. Now investigating...", state="running")
            else:
                status.update(label="Source resolution failed", state="error")

        if resolve_ok:
            with st.status("Step 2/2: Running cross-platform investigation...", expanded=True) as status:
                proc = subprocess.Popen(
                    [sys.executable, "-m", "scripts.investigate", str(topic_id)],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, bufsize=1,
                )
                for line in proc.stdout:
                    line = line.rstrip()
                    if "---" in line or "OK" in line or "SKIPPED" in line or "FAILED" in line or "===" in line or "Composite score" in line:
                        st.text(line.split("] ", 1)[-1] if "] " in line else line)
                proc.wait()
                if proc.returncode == 0:
                    status.update(label="Investigation complete", state="complete")
                    st.toast("Setup complete -- sources resolved and data pulled.")
                else:
                    status.update(label="Investigation finished with errors", state="error")
                    st.toast("Investigation finished with errors.", icon="\u26a0\ufe0f")
            st.rerun()

    with st.expander("Advanced"):
        adv_col1, adv_col2 = st.columns(2)
        with adv_col1:
            resolve_clicked = st.button("Resolve Sources", key="resolve_btn",
                                         help="Use LLM to find source identifiers (Wikipedia articles, AO3 tags, etc.)")
        with adv_col2:
            investigate_clicked = st.button("Investigate All Sources", key="investigate_btn")

        if investigate_clicked:
            with st.status("Running cross-platform investigation...", expanded=True) as status:
                proc = subprocess.Popen(
                    [sys.executable, "-m", "scripts.investigate", str(topic_id)],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, bufsize=1,
                )
                for line in proc.stdout:
                    line = line.rstrip()
                    if "---" in line or "OK" in line or "SKIPPED" in line or "FAILED" in line or "===" in line or "Composite score" in line:
                        st.text(line.split("] ", 1)[-1] if "] " in line else line)
                proc.wait()
                if proc.returncode == 0:
                    status.update(label="Investigation complete", state="complete")
                    st.toast("Investigation complete.")
                else:
                    status.update(label="Investigation finished with errors", state="error")
                    st.toast("Investigation finished with errors.", icon="\u26a0\ufe0f")

        if resolve_clicked:
            with st.status("Resolving source identifiers via LLM...", expanded=True) as status:
                proc = subprocess.Popen(
                    [sys.executable, "-m", "scripts.resolve_sources", str(topic_id)],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, bufsize=1,
                )
                for line in proc.stdout:
                    line = line.rstrip()
                    if "RESOLVED" in line or "MISSING" in line or "EXISTING" in line or "===" in line or "Stored" in line or "Claude" in line or "OK" in line or "NOT FOUND" in line:
                        st.text(line.split("] ", 1)[-1] if "] " in line else line)
                proc.wait()
                if proc.returncode == 0:
                    status.update(label="Source resolution complete", state="complete")
                    st.toast("Source resolution complete.")
                else:
                    status.update(label="Source resolution failed", state="error")
                    st.toast("Source resolution failed.", icon="\u26a0\ufe0f")
                st.rerun()

    # Show current source_config
    if source_config:
        with st.expander(f"Source Config ({len(source_config)} sources)", expanded=False):
            st.json(source_config)

    # Source status grid (2 rows of 4)
    ALL_SOURCES = ["google_trends", "reddit", "wikipedia", "ao3", "goodreads", "tumblr", "youtube", "keepa"]
    source_data_rows = execute_query(
        "SELECT DISTINCT source FROM signal_snapshot WHERE topic_id = %s", [topic_id]
    )
    sources_with_data = {r["source"] for r in source_data_rows}
    for row_sources in [ALL_SOURCES[:4], ALL_SOURCES[4:]]:
        row_cols = st.columns(4)
        for i, src in enumerate(row_sources):
            with row_cols[i]:
                label = src.replace("_", " ").title()
                if src in sources_with_data:
                    st.markdown(f":green[**{label}**]  \nData")
                elif src in source_config:
                    st.markdown(f":orange[**{label}**]  \nConfigured")
                else:
                    st.markdown(f":gray[**{label}**]  \nNot set up")

    if not has_signals:
        st.info("No signal data yet. Click **Set Up & Investigate** above to resolve sources and pull initial data.")
        st.stop()

    # ── Time range selector ──
    min_date, max_date = get_data_range(topic_id)
    data_span_days = (max_date - min_date).days

    time_options = ["90 days", "6 months", "1 year", "All time"]
    time_days = {"90 days": 90, "6 months": 180, "1 year": 365, "All time": data_span_days + 1}

    if data_span_days > 365:
        default_idx = 3
    elif data_span_days > 180:
        default_idx = 2
    elif data_span_days > 90:
        default_idx = 1
    else:
        default_idx = 0

    selected_range = st.selectbox(
        "Time range", time_options, index=default_idx,
        help=f"Data available from {min_date} to {max_date} ({data_span_days} days)",
    )
    lookback_days = time_days[selected_range]

    # ── Summary metrics ──
    st.divider()

    signals = get_latest_signals(topic_id)
    signal_map = {}
    for s in signals:
        signal_map[(s["source"], s["metric_name"])] = s["metric_value"]

    score = get_latest_score(topic_id)

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        composite = float(score["composite_score"]) if score else 0
        change_7d = score.get("score_7d_change") if score else None
        st.metric(
            "Composite Score",
            f"{composite:.1f}",
            delta=f"{change_7d:+.1f}" if change_7d is not None else None,
        )
    with col2:
        subs = signal_map.get(("reddit", "subscriber_count"), 0)
        st.metric("Reddit Subscribers", f"{int(subs):,}")
    with col3:
        interest = signal_map.get(("google_trends", "interest_over_time"), 0)
        st.metric("Google Search Interest", f"{int(interest)}/100")
    with col4:
        platforms = int(score.get("platform_count", 0)) if score else 0
        sources_active = set()
        for s in signals:
            if s["metric_value"] and float(s["metric_value"]) > 0:
                sources_active.add(s["source"])
        st.metric("Sources with Data", f"{len(sources_active)}")

    # ── Reddit Detail ──
    communities = get_reddit_communities(topic_id)
    if communities:
        st.divider()
        st.subheader("Reddit Communities")

        for c in communities:
            sub_name = c["subreddit"]
            subs = c.get("subscribers") or 0
            active = c.get("active_users") or 0
            posts = c.get("posts_24h") or 0
            comments = c.get("comments_24h") or 0
            avg_score = c.get("avg_post_score") or 0

            with st.container():
                rc1, rc2, rc3, rc4, rc5 = st.columns(5)
                with rc1:
                    st.markdown(f"**r/{sub_name}**")
                with rc2:
                    st.metric("Subscribers", f"{subs:,}")
                with rc3:
                    st.metric("Posts (24h)", f"{posts:,}")
                with rc4:
                    st.metric("Comments (24h)", f"{comments:,}")
                with rc5:
                    st.metric("Avg Post Score", f"{avg_score:.0f}")

        # Reddit aggregate trends
        reddit_signals = get_signal_history(topic_id, "reddit", days=lookback_days)
        if reddit_signals and len(reddit_signals) > 0:
            st.markdown("**Reddit Trends**")
            sub_data = [dict(r) for r in reddit_signals if r["metric_name"] == "subscriber_count"]
            post_data = [dict(r) for r in reddit_signals if r["metric_name"] == "posts_per_day_avg"]
            comment_data = [dict(r) for r in reddit_signals if r["metric_name"] == "comments_per_post_avg"]

            if len(sub_data) > 1:
                trend_line_chart(sub_data, "snapshot_date", "metric_value",
                                 title="Total Subscribers Over Time", color="#FF4500")
            if len(post_data) > 1:
                trend_line_chart(post_data, "snapshot_date", "metric_value",
                                 title="Posts Per Day", color="#FF4500")
            if len(comment_data) > 1:
                trend_line_chart(comment_data, "snapshot_date", "metric_value",
                                 title="Comments Per Post", color="#FF4500")

        # Per-community history
        community_history = get_reddit_community_history(topic_id, days=lookback_days)
        if community_history and len(community_history) > 1:
            st.markdown("**Per-Community Subscriber Growth**")
            import pandas as pd
            df = pd.DataFrame([dict(r) for r in community_history])
            if not df.empty and len(df["snapshot_date"].unique()) > 1:
                import plotly.express as px
                fig = px.line(df, x="snapshot_date", y="subscribers", color="subreddit",
                              markers=True)
                fig.update_layout(
                    height=350,
                    margin=dict(l=40, r=20, t=20, b=40),
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                )
                st.plotly_chart(fig, width="stretch")

    # ── Google Trends Detail ──
    gt_signals = get_signal_history(topic_id, "google_trends", days=lookback_days)
    if gt_signals:
        st.divider()
        st.subheader("Google Trends")

        gt_map = {}
        for s in gt_signals:
            if s["snapshot_date"] not in gt_map:
                gt_map[s["snapshot_date"]] = {}
            gt_map[s["snapshot_date"]][s["metric_name"]] = float(s["metric_value"])

        latest_gt = gt_map.get(max(gt_map.keys()), {}) if gt_map else {}

        gc1, gc2, gc3 = st.columns(3)
        with gc1:
            st.metric("Search Interest", f"{latest_gt.get('interest_over_time', 0):.0f}/100")
        with gc2:
            st.metric("7-Day Avg Interest", f"{latest_gt.get('interest_7d_avg', 0):.1f}")
        with gc3:
            rising = int(latest_gt.get("related_rising_count", 0))
            breakout = latest_gt.get("breakout_flag", 0)
            label = f"{rising} rising queries"
            if breakout >= 1:
                label += " (BREAKOUT)"
            st.metric("Related Queries", label)

        interest_data = [dict(r) for r in gt_signals if r["metric_name"] == "interest_over_time"]
        if len(interest_data) > 1:
            trend_line_chart(interest_data, "snapshot_date", "metric_value",
                             title="Search Interest Over Time", color="#4285F4")

    # ── Kindle Detail ──
    kindle_cats = get_kindle_categories(topic_id)
    kindle_signals = get_signal_history(topic_id, "kindle", days=lookback_days)
    if kindle_cats or kindle_signals:
        st.divider()
        st.subheader("Kindle")

        if kindle_cats:
            st.markdown("**Tracked Categories:** " + ", ".join(c["category_name"] for c in kindle_cats))

        if kindle_signals:
            kindle_map = {}
            for s in kindle_signals:
                if s["snapshot_date"] not in kindle_map:
                    kindle_map[s["snapshot_date"]] = {}
                kindle_map[s["snapshot_date"]][s["metric_name"]] = float(s["metric_value"])

            latest_kindle = kindle_map.get(max(kindle_map.keys()), {}) if kindle_map else {}

            kc1, kc2, kc3 = st.columns(3)
            with kc1:
                churn = latest_kindle.get("top10_churn_rate", 0) * 100
                st.metric("Top-10 Churn Rate", f"{churn:.0f}%")
            with kc2:
                ku = latest_kindle.get("ku_percentage_top20", 0)
                st.metric("KU in Top 20", f"{ku:.0f}%")
            with kc3:
                rising = int(latest_kindle.get("rising_author_count", 0))
                st.metric("Rising Authors (new in 30d)", str(rising))

    # ── Composite Score Trend ──
    score_history = get_score_history(topic_id, days=lookback_days)
    if score_history and len(score_history) > 1:
        st.divider()
        st.subheader("Score Trends")

        tab1, tab2 = st.tabs(["Composite Score", "Per-Platform Velocity"])
        with tab1:
            trend_line_chart(
                [dict(r) for r in score_history],
                x_col="score_date", y_col="composite_score",
                title="Composite Score Over Time",
            )
        with tab2:
            multi_line_chart(
                [dict(r) for r in score_history],
                x_col="score_date",
                y_cols=["google_trends_velocity", "reddit_velocity", "kindle_velocity"],
                labels={
                    "google_trends_velocity": "Google Trends",
                    "reddit_velocity": "Reddit",
                    "kindle_velocity": "Kindle",
                },
                title="Platform Velocity Over Time",
            )

    # ── Fandom Profile ──
    profile = get_fandom_profile(topic_id)
    if profile and profile.get("profile_json"):
        st.divider()
        st.subheader("Fandom Profile")
        pj = profile["profile_json"]
        if isinstance(pj, dict):
            if pj.get("summary"):
                st.markdown(pj["summary"])
            if pj.get("why_growing"):
                st.markdown(f"**Why Growing:** {pj['why_growing']}")
            if pj.get("pitch_hook"):
                st.info(f"**Pitch Hook:** {pj['pitch_hook']}")

    # ── Adaptation Signals ──
    adaptations = get_adaptation_signals(topic_id)
    if adaptations:
        st.divider()
        st.subheader("Adaptation Tracker")
        for a in adaptations:
            st.markdown(
                f"- **{a.get('signal_type', '')}**: {a.get('title', '')} "
                f"({a.get('network_or_platform', '')}) - {a.get('source_name', '')}"
            )

except Exception as e:
    st.error(f"Error loading topic: {e}")
    st.info("Make sure the database is running. Run migrations from the Operations page if needed.")
    st.page_link("app_pages/operations.py", label="Go to Operations", icon="🔧")
