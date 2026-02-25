import streamlit as st
import pandas as pd
from datetime import date, timedelta

from db.connection import execute_query, execute_write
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


def _bordered_container():
    try:
        return st.container(border=True)
    except TypeError:
        return st.container()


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


# -----------------------------
# Data access (Daily Brief)
# -----------------------------


def watchlist_supported() -> bool:
    try:
        rows = execute_query("SELECT 1 FROM topic_watchlist LIMIT 1")
        _ = rows
        return True
    except Exception:
        return False


def bootstrap_watchlist_from_kindle_topics():
    if not watchlist_supported():
        return
    try:
        existing = execute_query("SELECT COUNT(*) as n FROM topic_watchlist WHERE is_active = TRUE")
        if existing and int(existing[0].get("n") or 0) > 0:
            return
    except Exception:
        return

    try:
        kindle_topics = execute_query(
            """
            SELECT id
            FROM topic
            WHERE status = 'active'
              AND (
                (source_config->'keepa'->'asins') IS NOT NULL
                OR EXISTS (
                    SELECT 1 FROM signal_snapshot ss
                    WHERE ss.topic_id = topic.id AND ss.source = 'kindle'
                    LIMIT 1
                )
              )
            ORDER BY updated_at DESC
            """
        )
        for r in kindle_topics:
            execute_write(
                """
                INSERT INTO topic_watchlist (topic_id, is_active, added_at)
                VALUES (%s, TRUE, NOW())
                ON CONFLICT (topic_id) DO UPDATE
                SET is_active = TRUE
                """,
                [r["id"]],
            )
    except Exception:
        return


def get_watchlist_topics(kindle_only: bool):
    if not watchlist_supported():
        return []
    where_kindle = ""
    if kindle_only:
        where_kindle = """
          AND (
            (t.source_config->'keepa'->'asins') IS NOT NULL
            OR EXISTS (
                SELECT 1 FROM signal_snapshot ss
                WHERE ss.topic_id = t.id AND ss.source = 'kindle'
                LIMIT 1
            )
          )
        """
    return execute_query(
        f"""
        SELECT tw.topic_id as id,
               t.display_name,
               t.status,
               t.source_config,
               EXISTS (SELECT 1 FROM signal_snapshot ss WHERE ss.topic_id = t.id LIMIT 1) as has_signals,
               tw.sort_order,
               tw.last_seen_snapshot_date,
               tw.last_seen_at
        FROM topic_watchlist tw
        JOIN topic t ON t.id = tw.topic_id
        WHERE tw.is_active = TRUE
          AND t.status = 'active'
          {where_kindle}
        ORDER BY tw.sort_order ASC, t.display_name ASC
        """
    )


def get_active_topics(kindle_only: bool):
    where_kindle = ""
    if kindle_only:
        where_kindle = """
          AND (
            (t.source_config->'keepa'->'asins') IS NOT NULL
            OR EXISTS (
                SELECT 1 FROM signal_snapshot ss
                WHERE ss.topic_id = t.id AND ss.source = 'kindle'
                LIMIT 1
            )
          )
        """
    return execute_query(
        f"""
        SELECT t.id,
               t.display_name,
               t.status,
               t.source_config,
               EXISTS (SELECT 1 FROM signal_snapshot ss WHERE ss.topic_id = t.id LIMIT 1) as has_signals
        FROM topic t
        WHERE t.status = 'active'
          {where_kindle}
        ORDER BY t.display_name ASC
        """
    )


def add_to_watchlist(topic_id: int):
    if not watchlist_supported():
        return
    execute_write(
        """
        INSERT INTO topic_watchlist (topic_id, is_active, added_at)
        VALUES (%s, TRUE, NOW())
        ON CONFLICT (topic_id) DO UPDATE
        SET is_active = TRUE
        """,
        [topic_id],
    )


def remove_from_watchlist(topic_id: int):
    if not watchlist_supported():
        return
    execute_write(
        "UPDATE topic_watchlist SET is_active = FALSE WHERE topic_id = %s",
        [topic_id],
    )

def clear_watchlist(topic_ids=None):
    if not watchlist_supported():
        return
    if topic_ids:
        execute_write(
            "UPDATE topic_watchlist SET is_active = FALSE WHERE topic_id = ANY(%s)",
            [topic_ids],
        )
    else:
        execute_write("UPDATE topic_watchlist SET is_active = FALSE WHERE is_active = TRUE")


def mark_seen(topic_ids):
    if not watchlist_supported() or not topic_ids:
        return
    execute_write(
        """
        UPDATE topic_watchlist tw
        SET last_seen_snapshot_date = s.max_date,
            last_seen_at = NOW()
        FROM (
            SELECT topic_id, MAX(snapshot_date) as max_date
            FROM signal_snapshot
            WHERE topic_id = ANY(%s)
            GROUP BY topic_id
        ) s
        WHERE tw.topic_id = s.topic_id
          AND tw.topic_id = ANY(%s)
          AND tw.is_active = TRUE
        """,
        [topic_ids, topic_ids],
    )
    execute_write(
        """
        UPDATE topic_watchlist
        SET last_seen_at = NOW()
        WHERE topic_id = ANY(%s)
          AND is_active = TRUE
          AND last_seen_at IS NULL
        """,
        [topic_ids],
    )


def get_latest_snapshot_dates(topic_ids):
    if not topic_ids:
        return {}
    rows = execute_query(
        """
        SELECT topic_id, MAX(snapshot_date) as max_date
        FROM signal_snapshot
        WHERE topic_id = ANY(%s)
        GROUP BY topic_id
        """,
        [topic_ids],
    )
    return {r["topic_id"]: r["max_date"] for r in rows}


def get_latest_scores_with_change(topic_ids, days=7):
    if not topic_ids:
        return {}
    rows = execute_query(
        """
        WITH latest AS (
            SELECT DISTINCT ON (topic_id)
                   topic_id, score_date, composite_score, composite_rank, platform_count
            FROM topic_score
            WHERE topic_id = ANY(%s)
            ORDER BY topic_id, score_date DESC
        ),
        prior AS (
            SELECT l.topic_id,
                   (
                     SELECT ts.composite_score
                     FROM topic_score ts
                     WHERE ts.topic_id = l.topic_id
                       AND ts.score_date <= l.score_date - (%s * INTERVAL '1 day')
                     ORDER BY ts.score_date DESC
                     LIMIT 1
                   ) AS score_prior
            FROM latest l
        )
        SELECT l.*,
               p.score_prior,
               CASE
                 WHEN p.score_prior IS NULL THEN NULL
                 ELSE (l.composite_score - p.score_prior)
               END AS score_change,
               CASE
                 WHEN p.score_prior IS NULL OR p.score_prior = 0 THEN NULL
                 ELSE (l.composite_score - p.score_prior) / p.score_prior
               END AS score_change_pct
        FROM latest l
        JOIN prior p ON p.topic_id = l.topic_id
        """,
        [topic_ids, days],
    )
    return {r["topic_id"]: r for r in rows}


def get_latest_metrics(topic_ids):
    if not topic_ids:
        return []
    return execute_query(
        """
        SELECT DISTINCT ON (ss.topic_id, ss.source, ss.metric_name)
               ss.topic_id, t.display_name, ss.source, ss.metric_name,
               ss.metric_value, ss.snapshot_date
        FROM signal_snapshot ss
        JOIN topic t ON t.id = ss.topic_id
        WHERE ss.topic_id = ANY(%s)
          AND t.status = 'active'
          AND ss.metric_name IN (
            'page_views', 'posts_per_day_avg', 'interest_over_time',
            'new_works', 'new_reviews_sampled', 'posts_per_day'
          )
        ORDER BY ss.topic_id, ss.source, ss.metric_name, ss.snapshot_date DESC
        """,
        [topic_ids],
    )


def get_prior_metrics(topic_ids, days=7, window=14):
    if not topic_ids:
        return []
    cutoff = date.today() - timedelta(days=window)
    target = date.today() - timedelta(days=days)
    return execute_query(
        """
        SELECT DISTINCT ON (ss.topic_id, ss.source, ss.metric_name)
               ss.topic_id, ss.source, ss.metric_name,
               ss.metric_value, ss.snapshot_date
        FROM signal_snapshot ss
        JOIN topic t ON t.id = ss.topic_id
        WHERE ss.topic_id = ANY(%s)
          AND t.status = 'active'
          AND ss.metric_name IN (
            'page_views', 'posts_per_day_avg', 'interest_over_time',
            'new_works', 'new_reviews_sampled', 'posts_per_day'
          )
          AND ss.snapshot_date <= %s
          AND ss.snapshot_date >= %s
        ORDER BY ss.topic_id, ss.source, ss.metric_name, ss.snapshot_date DESC
        """,
        [topic_ids, target, cutoff],
    )


def get_kindle_bsr(topic_ids):
    if not topic_ids:
        return []
    return execute_query(
        """
        SELECT topic_id, MIN(metric_value) as best_bsr
        FROM signal_snapshot
        WHERE topic_id = ANY(%s)
          AND source = 'kindle' AND metric_name LIKE 'bsr_%%'
          AND metric_name NOT LIKE '%%_cat_%%'
          AND snapshot_date = (
              SELECT MAX(snapshot_date) FROM signal_snapshot WHERE source = 'kindle'
          )
        GROUP BY topic_id
        """,
        [topic_ids],
    )


def get_kindle_bsr_prior(topic_ids):
    if not topic_ids:
        return []
    return execute_query(
        """
        WITH latest AS (
            SELECT MAX(snapshot_date) as d FROM signal_snapshot WHERE source = 'kindle'
        )
        SELECT topic_id, MIN(metric_value) as best_bsr
        FROM signal_snapshot, latest
        WHERE topic_id = ANY(%s)
          AND source = 'kindle' AND metric_name LIKE 'bsr_%%'
          AND metric_name NOT LIKE '%%_cat_%%'
          AND snapshot_date <= latest.d - INTERVAL '7 days'
          AND snapshot_date >= latest.d - INTERVAL '14 days'
        GROUP BY topic_id
        """,
        [topic_ids],
    )


def get_kindle_inbox_alerts(limit=20):
    return execute_query(
        """
        SELECT a.id, a.status, a.detected_date, a.bsr_current, a.bsr_30d_avg, a.bsr_improvement,
               a.asin, a.topic_id,
               kb.title, kb.author,
               kc.category_name
        FROM kindle_bsr_alert a
        JOIN kindle_book kb ON kb.id = a.book_id
        JOIN kindle_category kc ON kc.id = a.category_id
        WHERE a.status IN ('new', 'investigating')
        ORDER BY a.status ASC, a.detected_date DESC, a.bsr_improvement DESC NULLS LAST
        LIMIT %s
        """,
        [limit],
    )


def get_unresolved_discoveries(limit=10):
    gt = execute_query(
        """
        SELECT topic_title, growth_label, query_category, discovery_date
        FROM google_trends_discovery
        WHERE topic_id IS NULL
        ORDER BY discovery_date DESC
        LIMIT %s
        """,
        [limit],
    )
    yt = execute_query(
        """
        SELECT video_title as topic_title, search_query as query_category, discovery_date
        FROM youtube_discovery
        WHERE topic_id IS NULL
        ORDER BY discovery_date DESC
        LIMIT %s
        """,
        [limit],
    )
    return gt, yt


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


# -----------------------------
# Alerting helpers
# -----------------------------


def build_metric_alerts(latest_rows, prior_rows, kindle_now, kindle_prior):
    latest_map = {(r["topic_id"], r["source"], r["metric_name"]): r for r in latest_rows}
    prior_map = {(r["topic_id"], r["source"], r["metric_name"]): r for r in prior_rows}

    kindle_now_map = {r["topic_id"]: float(r["best_bsr"]) for r in kindle_now}
    kindle_prior_map = {r["topic_id"]: float(r["best_bsr"]) for r in kindle_prior}

    topic_names = {r["topic_id"]: r.get("display_name") for r in latest_rows}

    alerts = []
    alerted_topics = set()

    for (tid, source, metric), curr in latest_map.items():
        name = topic_names.get(tid, f"Topic {tid}")
        curr_val = float(curr["metric_value"]) if curr["metric_value"] is not None else None
        if curr_val is None or curr_val == 0:
            continue

        prev = prior_map.get((tid, source, metric))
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

    try:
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


# -----------------------------
# UI rendering
# -----------------------------


def render_topic_card(
    topic,
    latest_score,
    latest_snapshot_date,
    last_seen_snapshot_date,
    kindle_bsr_now,
    kindle_bsr_prior,
    latest_rows,
    prior_rows,
):
    tid = int(topic["id"])
    name = topic["display_name"]

    latest_metric_map = {(r["source"], r["metric_name"]): r for r in latest_rows if r["topic_id"] == tid}
    prior_metric_map = {(r["source"], r["metric_name"]): r for r in prior_rows if r["topic_id"] == tid}

    new_since_seen = (
        latest_snapshot_date is not None
        and (last_seen_snapshot_date is None or latest_snapshot_date > last_seen_snapshot_date)
    )

    with _bordered_container():
        top_left, top_right = st.columns([4, 2])
        with top_left:
            title = f"**{name}**"
            if new_since_seen:
                title += "  ·  `new`"
            st.markdown(title)
            if latest_snapshot_date:
                st.caption(f"Latest data: {latest_snapshot_date}")
            elif topic.get("has_signals") is False:
                st.caption("No signal data yet")

        with top_right:
            open_col, seen_col = st.columns(2)
            with open_col:
                if st.button("Open", key=f"open_{tid}", use_container_width=True):
                    st.session_state["selected_topic_id"] = tid
                    st.switch_page("app_pages/topic_detail.py")
            with seen_col:
                if st.button("Mark seen", key=f"seen_{tid}", use_container_width=True, disabled=not new_since_seen):
                    mark_seen([tid])
                    st.rerun()

        m1, m2, m3, m4 = st.columns(4)
        if latest_score:
            m1.metric("Score", f"{float(latest_score['composite_score']):.2f}")
            m2.metric("Rank", f"#{int(latest_score['composite_rank'])}" if latest_score.get("composite_rank") else "-")
            chg = latest_score.get("score_change")
            chg_pct = latest_score.get("score_change_pct")
            if chg is not None:
                delta = f"{chg:+.2f}"
                if chg_pct is not None:
                    delta += f" ({chg_pct:+.0%})"
                m3.metric("7d Δ", delta)
            else:
                m3.metric("7d Δ", "-")
            m4.metric("Platforms", int(latest_score["platform_count"]) if latest_score.get("platform_count") is not None else 0)
        else:
            m1.metric("Score", "-")
            m2.metric("Rank", "-")
            m3.metric("7d Δ", "-")
            m4.metric("Platforms", "-")

        kb1, kb2 = st.columns(2)
        if kindle_bsr_now:
            kb1.metric("Best Kindle BSR", f"#{kindle_bsr_now:,.0f}")
        else:
            kb1.metric("Best Kindle BSR", "-")
        if kindle_bsr_now and kindle_bsr_prior and kindle_bsr_prior > 0:
            kb2.metric("7d BSR Δ", f"{(kindle_bsr_prior - kindle_bsr_now):+,.0f}")
        else:
            kb2.metric("7d BSR Δ", "-")

        st.markdown("**What changed (7d)**")
        bullets = []
        for (src, metric), label in METRIC_COLUMNS.items():
            curr_row = latest_metric_map.get((src, metric))
            prev_row = prior_metric_map.get((src, metric))
            curr = float(curr_row["metric_value"]) if curr_row and curr_row["metric_value"] is not None else None
            prev = float(prev_row["metric_value"]) if prev_row and prev_row["metric_value"] is not None else None
            if curr is None:
                continue
            if prev is None or prev == 0:
                bullets.append(f"- {label}: {_fmt(curr)} (new)")
            else:
                ratio = curr / prev
                if ratio >= 1.2:
                    bullets.append(f"- {label}: {_fmt(curr)} (was {_fmt(prev)}, {ratio:.1f}x)")
        if not bullets:
            st.caption("No major spikes detected in the tracked summary metrics.")
        else:
            st.markdown("\n".join(bullets[:4]))


def render_manage_watchlist(all_topics, watchlist_ids):
    st.subheader("Manage watchlist")
    if not watchlist_supported():
        st.info("Watchlist table not found. Run the new migration to enable this feature.")
        return

    with st.expander("Danger zone", expanded=False):
        st.caption("Bulk actions for your watchlist.")
        confirm = st.text_input(
            "Type CLEAR to remove all topics from your watchlist",
            value="",
            key="watchlist_clear_confirm",
        )
        if st.button(
            "Remove all from watchlist",
            key="watchlist_clear_btn",
            type="secondary",
            use_container_width=True,
            disabled=(confirm.strip().upper() != "CLEAR"),
        ):
            clear_watchlist()
            st.rerun()

    active_topics = [(t["display_name"], int(t["id"])) for t in all_topics]
    active_topics.sort(key=lambda x: x[0].lower())

    add_options = [(n, tid) for (n, tid) in active_topics if tid not in watchlist_ids]
    remove_options = [(n, tid) for (n, tid) in active_topics if tid in watchlist_ids]

    col_a, col_b = st.columns(2)
    with col_a:
        to_add = st.multiselect(
            "Add topics",
            options=[tid for _, tid in add_options],
            format_func=lambda tid: next((n for n, x in add_options if x == tid), str(tid)),
            key="watchlist_add",
        )
        if st.button("Add to watchlist", key="watchlist_add_btn", disabled=not bool(to_add)):
            for tid in to_add:
                add_to_watchlist(int(tid))
            st.rerun()

    with col_b:
        to_remove = st.multiselect(
            "Remove topics",
            options=[tid for _, tid in remove_options],
            format_func=lambda tid: next((n for n, x in remove_options if x == tid), str(tid)),
            key="watchlist_remove",
        )
        if st.button("Remove from watchlist", key="watchlist_remove_btn", disabled=not bool(to_remove)):
            for tid in to_remove:
                remove_from_watchlist(int(tid))
            st.rerun()


# -----------------------------
# Page
# -----------------------------


st.title("Daily Brief")
st.caption("Watchlist + inbox + what changed")

with st.expander("How this works", expanded=False):
    st.markdown(
        """
```text
1) Scan Kindle categories (Operations) → kindle_ranking
2) Detect spikes → kindle_bsr_alert
3) Triage spikes (Kindle Discovery) → Track
4) Tracked topics land here (Watchlist) → mark seen / open Topic Detail
5) Backtests is separate (deep analysis)
```"""
    )

wl_supported = watchlist_supported()
if not wl_supported:
    st.warning(
        "Watchlist is not enabled in your database yet. "
        "Apply `db/migrations/002_add_topic_watchlist.sql` (or re-run `db.init_db()` on a fresh DB)."
    )

try:
    view_default = 0 if wl_supported else 1
    view = "My Watchlist" if view_default == 0 else "All Active"
    kindle_only = True
    change_days = "7d"
    show_sparklines = False

    with st.expander("Advanced filters", expanded=False):
        col1, col2, col3, col4 = st.columns([1.2, 1.2, 1.2, 1.4])
        with col1:
            view = st.selectbox(
                "View",
                ["My Watchlist", "All Active"],
                index=view_default,
                key="daily_brief_view",
            )
        with col2:
            kindle_only = st.toggle("Kindle-only", value=True, key="daily_brief_kindle_only")
        with col3:
            change_days = st.selectbox("Compare", ["7d", "14d"], index=0, key="daily_brief_change_days")
        with col4:
            show_sparklines = st.toggle("Show sparklines", value=False, key="daily_brief_sparklines")

    days = 7 if change_days == "7d" else 14

    bootstrap_watchlist_from_kindle_topics()

    all_topics = get_active_topics(kindle_only=kindle_only)
    if not all_topics:
        st.warning("No active topics found. Create topics from Kindle Discovery or Operations.")
        st.stop()

    if view == "My Watchlist":
        watchlist = get_watchlist_topics(kindle_only=kindle_only)
        if not watchlist:
            st.info("No watchlist topics yet.")
            if watchlist_supported():
                if st.button("Add all active Kindle topics to my watchlist", key="bootstrap_watchlist_btn"):
                    bootstrap_watchlist_from_kindle_topics()
                    st.rerun()
            st.stop()
        topics = watchlist
    else:
        topics = all_topics

    topic_ids = [int(t["id"]) for t in topics]
    watchlist_ids = set(int(t["id"]) for t in get_watchlist_topics(kindle_only=False)) if watchlist_supported() else set()

    latest_rows = get_latest_metrics(topic_ids)
    prior_rows = get_prior_metrics(topic_ids, days=days, window=max(14, days * 2))
    kindle_now_rows = get_kindle_bsr(topic_ids)
    kindle_prior_rows = get_kindle_bsr_prior(topic_ids)

    latest_scores = get_latest_scores_with_change(topic_ids, days=days)
    latest_snapshot_dates = get_latest_snapshot_dates(topic_ids)

    kindle_now = {r["topic_id"]: float(r["best_bsr"]) for r in kindle_now_rows if r.get("best_bsr") is not None}
    kindle_prior = {r["topic_id"]: float(r["best_bsr"]) for r in kindle_prior_rows if r.get("best_bsr") is not None}

    tabs = st.tabs(["Inbox", "Watchlist", "Manage"])

    with tabs[1]:
        alerts, alerted_topics = build_metric_alerts(latest_rows, prior_rows, kindle_now_rows, kindle_prior_rows)
        if alerts:
            render_alerts_section(alerts)

        top_left, top_right = st.columns([3, 2])
        with top_left:
            st.subheader("Top movers")
        with top_right:
            if view == "My Watchlist" and watchlist_supported():
                b1, b2 = st.columns(2)
                with b1:
                    if st.button("Mark all seen", key="mark_all_seen_btn", use_container_width=True):
                        mark_seen(topic_ids)
                        st.rerun()
                with b2:
                    if st.button(
                        "Remove all",
                        key="watchlist_remove_all_quick_btn",
                        use_container_width=True,
                        help="Removes all topics from your watchlist (does not delete topics).",
                    ):
                        st.session_state["watchlist_remove_all_pending"] = True
                        st.rerun()

        if st.session_state.get("watchlist_remove_all_pending"):
            with st.modal("Remove all watchlist topics?"):
                st.write("This removes all topics from your Daily Brief watchlist. Topics remain in the database.")
                c1, c2 = st.columns(2)
                with c1:
                    if st.button("Cancel", key="watchlist_remove_all_cancel", use_container_width=True):
                        st.session_state["watchlist_remove_all_pending"] = False
                        st.rerun()
                with c2:
                    if st.button("Remove all", key="watchlist_remove_all_confirm", type="primary", use_container_width=True):
                        clear_watchlist(topic_ids)
                        st.session_state["watchlist_remove_all_pending"] = False
                        st.rerun()

        def sort_key(t):
            tid = int(t["id"])
            latest_d = latest_snapshot_dates.get(tid)
            last_seen_d = t.get("last_seen_snapshot_date")
            new_flag = int(latest_d is not None and (last_seen_d is None or latest_d > last_seen_d))
            score_row = latest_scores.get(tid) or {}
            score_change = float(score_row.get("score_change") or 0.0)
            bsr_now = kindle_now.get(tid)
            bsr_prev = kindle_prior.get(tid)
            bsr_improve = float((bsr_prev - bsr_now) if (bsr_now and bsr_prev) else 0.0)
            return (new_flag, score_change, bsr_improve)

        topics_sorted = sorted(topics, key=sort_key, reverse=True)

        for t in topics_sorted[:20]:
            tid = int(t["id"])
            render_topic_card(
                topic=t,
                latest_score=latest_scores.get(tid),
                latest_snapshot_date=latest_snapshot_dates.get(tid),
                last_seen_snapshot_date=t.get("last_seen_snapshot_date"),
                kindle_bsr_now=kindle_now.get(tid),
                kindle_bsr_prior=kindle_prior.get(tid),
                latest_rows=latest_rows,
                prior_rows=prior_rows,
            )
            if show_sparklines and tid in alerted_topics:
                with st.expander("Sparklines", expanded=False):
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

        with st.expander("All topics table", expanded=False):
            rows = []
            for t in topics:
                tid = int(t["id"])
                score_row = latest_scores.get(tid) or {}
                rows.append(
                    {
                        "Topic": t["display_name"],
                        "ID": tid,
                        "Watchlisted": tid in watchlist_ids,
                        "Latest data": str(latest_snapshot_dates.get(tid) or ""),
                        "Score": float(score_row["composite_score"]) if score_row.get("composite_score") is not None else None,
                        f"{days}d score Δ": float(score_row["score_change"]) if score_row.get("score_change") is not None else None,
                        "Best Kindle BSR": kindle_now.get(tid),
                    }
                )
            df = pd.DataFrame(rows)
            st.dataframe(
                df,
                hide_index=True,
                width="stretch",
                column_config={
                    "Score": st.column_config.NumberColumn(format="%.2f"),
                    f"{days}d score Δ": st.column_config.NumberColumn(format="%.2f"),
                    "Best Kindle BSR": st.column_config.NumberColumn(format="%,.0f"),
                },
            )

    with tabs[0]:
        st.subheader("Inbox")
        st.caption("Things that need a decision (triage).")

        inbox = get_kindle_inbox_alerts(limit=20)
        if inbox:
            c1, c2 = st.columns([3, 2])
            with c1:
                st.markdown("**Kindle BSR alerts**")
            with c2:
                if st.button("Open Kindle Discovery", key="open_kindle_discovery_btn", use_container_width=True):
                    st.session_state["alert_status"] = "new"
                    st.switch_page("app_pages/kindle_monitor.py")

            for a in inbox:
                with _bordered_container():
                    left, right = st.columns([4, 1])
                    with left:
                        title = a["title"]
                        if a.get("author"):
                            title += f" — {a['author']}"
                        st.markdown(f"**{title}**")
                        st.caption(f"{a['status']} · {a['category_name']} · detected {a['detected_date']}")

                        bsr_now = a.get("bsr_current")
                        bsr_avg = a.get("bsr_30d_avg")
                        if bsr_now:
                            detail = f"BSR now: #{int(bsr_now):,}"
                            if bsr_avg:
                                detail += f" (30d avg #{int(bsr_avg):,})"
                            st.write(detail)

                    with right:
                        if a.get("topic_id"):
                            if st.button("Open", key=f"inbox_open_{a['id']}", use_container_width=True):
                                st.session_state["selected_topic_id"] = int(a["topic_id"])
                                st.switch_page("app_pages/topic_detail.py")
                        else:
                            if st.button("Triage", key=f"inbox_triage_{a['id']}", use_container_width=True):
                                st.session_state["alert_status"] = a["status"]
                                st.switch_page("app_pages/kindle_monitor.py")
        else:
            st.info("No Kindle alerts in 'new' / 'investigating'.")

        try:
            gt, yt = get_unresolved_discoveries(limit=8)
            if gt or yt:
                st.divider()
                st.markdown("**Other discoveries (untracked)**")
                if gt:
                    st.markdown("Google Trends")
                    for i, d in enumerate(gt):
                        label = f"{d.get('growth_label', '')} " if d.get("growth_label") else ""
                        st.write(f"{label}{d['topic_title']} ({d.get('query_category', '')}) — {d['discovery_date']}")
                if yt:
                    st.markdown("YouTube")
                    for i, d in enumerate(yt):
                        st.write(f"{d['topic_title'][:90]} ({d.get('query_category', '')}) — {d['discovery_date']}")
                st.caption("Track these from Kindle Discovery → Other Discoveries.")
        except Exception:
            pass

    with tabs[2]:
        render_manage_watchlist(all_topics=all_topics, watchlist_ids=watchlist_ids)

except Exception as e:
    st.error(f"Database error: {e}")
    st.info("Make sure PostgreSQL is running and the schema is initialized.")
    st.page_link("app_pages/operations.py", label="Go to Operations", icon="🔧")
