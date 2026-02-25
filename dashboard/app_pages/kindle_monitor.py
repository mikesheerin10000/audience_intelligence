import json
import subprocess
import sys

import streamlit as st
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import pandas as pd

from db.connection import execute_query, execute_write
from engine.topic_resolver import create_topic


def get_unresolved_discoveries():
    gt_query = """
        SELECT topic_title, growth_label, query_category, discovery_date
        FROM google_trends_discovery
        WHERE topic_id IS NULL
        ORDER BY discovery_date DESC
        LIMIT 20
    """
    yt_query = """
        SELECT video_title as topic_title, search_query as query_category, discovery_date
        FROM youtube_discovery
        WHERE topic_id IS NULL
        ORDER BY discovery_date DESC
        LIMIT 20
    """
    gt = execute_query(gt_query)
    yt = execute_query(yt_query)
    return gt, yt

st.title("Kindle Discovery")
st.caption("Detect organic BSR spikes in Kindle subcategories and promote promising books to tracked topics.")

with st.expander("How does this work?", expanded=False):
    st.markdown(
        "The scanner monitors Kindle bestseller lists for **organic BSR spikes** -- books "
        "rising rapidly in rank without price drops or heavy promotion.\n\n"
        "- **New** alerts need triage. Check the BSR chart and cross-platform signals.\n"
        "- **Later** saves an alert to your inbox.\n"
        "- **Track** creates a tracked topic with the book's ASIN pre-configured, "
        "then takes you to Topic Detail to set up remaining sources."
    )


def get_active_alerts(status="new"):
    return execute_query(
        """
        SELECT a.*, kb.title, kb.author, kb.kindle_unlimited,
               kc.category_name, kc.amazon_node_id
        FROM kindle_bsr_alert a
        JOIN kindle_book kb ON kb.id = a.book_id
        JOIN kindle_category kc ON kc.id = a.category_id
        WHERE a.status = %s
        ORDER BY a.bsr_improvement DESC
        """,
        [status],
    )


def get_book_bsr_timeline(book_id, category_id):
    return execute_query(
        """
        SELECT snapshot_date, bsr, price, rank_position
        FROM kindle_ranking
        WHERE book_id = %s AND category_id = %s AND bsr IS NOT NULL
        ORDER BY snapshot_date ASC
        """,
        (book_id, category_id),
    )

def get_all_kindle_categories():
    return execute_query(
        """
        SELECT id, amazon_node_id, category_name, parent_path, category_path, tracked
        FROM kindle_category
        ORDER BY parent_path NULLS LAST, category_name ASC
        """
    )


def set_categories_tracked(category_ids, tracked: bool):
    if not category_ids:
        return
    execute_write(
        "UPDATE kindle_category SET tracked = %s WHERE id = ANY(%s)",
        [tracked, category_ids],
    )


def get_tracked_categories():
    return execute_query(
        """
        SELECT id, category_name, amazon_node_id
        FROM kindle_category
        WHERE tracked = TRUE
        ORDER BY category_name
        """
    )


def run_command(cmd: list[str], label: str, filter_fn=None):
    with st.status(label, expanded=True) as status:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        for line in proc.stdout:
            line = line.rstrip()
            if filter_fn is None or filter_fn(line):
                st.text(line)
        proc.wait()
        if proc.returncode == 0:
            status.update(label=f"{label} -- done", state="complete")
            st.toast(f"{label} complete.")
        else:
            status.update(label=f"{label} -- errors", state="error")
            st.toast(f"{label} failed.", icon="⚠️")
    return proc.returncode


def _spiking_in_summary(alert_row):
    corr = alert_row.get("corroboration") or {}
    if not isinstance(corr, dict):
        return alert_row.get("category_name", "")
    spiking = corr.get("spiking_categories") or []
    if isinstance(spiking, list) and spiking:
        parts = []
        for c in spiking[:3]:
            cat = (c or {}).get("category")
            imp = (c or {}).get("improvement")
            if cat and imp:
                parts.append(f"{cat} ({imp})")
            elif cat:
                parts.append(cat)
        if parts:
            return ", ".join(parts)
    return alert_row.get("category_name", "")


def _run_topic_auto_setup(topic_id: int):
    rc = run_command(
        [sys.executable, "-m", "scripts.resolve_sources", str(topic_id)],
        "Step 1/2: Resolve Sources",
        filter_fn=lambda line: any(
            k in line
            for k in [
                "RESOLVED",
                "MISSING",
                "EXISTING",
                "Stored",
                "OK",
                "NOT FOUND",
                "===",
            ]
        ),
    )
    if rc != 0:
        return False

    rc = run_command(
        [sys.executable, "-m", "scripts.investigate", str(topic_id)],
        "Step 2/2: Investigate All Sources",
        filter_fn=lambda line: any(
            k in line
            for k in [
                "Composite score",
                "OK",
                "SKIPPED",
                "FAILED",
                "ERROR",
                "---",
                "===",
            ]
        ),
    )
    return rc == 0


def _track_alert_as_topic(alert_row, auto_setup: bool):
    topic_id = create_topic(alert_row["title"], category="Books")
    asin_config = {alert_row["asin"]: alert_row["title"]}
    execute_write(
        """UPDATE topic
           SET source_config = COALESCE(source_config, '{}'::jsonb)
               || jsonb_build_object('keepa', jsonb_build_object('asins', %s::jsonb))
           WHERE id = %s""",
        [json.dumps(asin_config), topic_id],
    )
    try:
        execute_write(
            """
            INSERT INTO topic_watchlist (topic_id, is_active, added_at)
            VALUES (%s, TRUE, NOW())
            ON CONFLICT (topic_id) DO UPDATE
            SET is_active = TRUE
            """,
            [topic_id],
        )
    except Exception:
        pass
    execute_write(
        "UPDATE kindle_bsr_alert SET status = 'promoted', topic_id = %s, updated_at = NOW() WHERE id = %s",
        [topic_id, alert_row["id"]],
    )

    if auto_setup:
        ok = _run_topic_auto_setup(topic_id)
        if not ok:
            st.session_state["selected_topic_id"] = topic_id
            st.toast("Tracked topic, but auto-setup failed. You can retry from Topic Detail.", icon="⚠️")
            st.switch_page("app_pages/topic_detail.py")
            return

    st.session_state["selected_topic_id"] = topic_id
    st.toast(f"Now tracking: {alert_row['title']}")
    st.switch_page("app_pages/topic_detail.py")


def get_alert_counts():
    rows = execute_query(
        """
        SELECT status, COUNT(*) as count
        FROM kindle_bsr_alert
        GROUP BY status
        """,
    )
    return {r["status"]: r["count"] for r in rows}


# Alert counts
counts = get_alert_counts()
col1, col2, col3, col4 = st.columns(4)
col1.metric("New Alerts", counts.get("new", 0))
col2.metric("Later", counts.get("investigating", 0))
col3.metric("Tracked", counts.get("promoted", 0))
col4.metric("Dismissed", counts.get("dismissed", 0))

with st.expander("Track a book/IP manually"):
    st.caption("Use this when you want to track something that didn’t come from a Kindle spike alert.")
    new_title = st.text_input("Title (book or IP)", key="new_topic_title")
    new_category = st.selectbox("Category", [
        "Fantasy/Romance", "Contemporary Romance", "Historical Romance",
        "Historical Fiction", "Science Fiction", "Fantasy", "Thriller/Mystery",
        "Horror", "Literary Fiction", "Food/Cooking", "Home/Organization",
        "Gaming", "Drama", "Other",
    ], key="new_topic_category")
    if st.button("Create Topic", key="create_topic_btn"):
        if new_title.strip():
            new_id = create_topic(new_title.strip(), category=new_category)
            try:
                execute_write(
                    """
                    INSERT INTO topic_watchlist (topic_id, is_active, added_at)
                    VALUES (%s, TRUE, NOW())
                    ON CONFLICT (topic_id) DO UPDATE
                    SET is_active = TRUE
                    """,
                    [new_id],
                )
            except Exception:
                pass
            st.session_state["selected_topic_id"] = new_id
            st.toast(f"Created topic: {new_title.strip()}")
            st.switch_page("app_pages/topic_detail.py")
        else:
            st.warning("Enter a title")

st.divider()

# Inbox
st.subheader("Inbox")
st.caption(
    "This is your Kindle triage queue. The simplest flow is: **Track** → Topic Detail. "
    "Category management and pipeline tools live in **Operations**."
)
st.page_link("app_pages/operations.py", label="Open Operations (categories, pipeline, backfills)", icon="🔧")

st.divider()

with st.expander("How this works", expanded=False):
    st.markdown(
        """
```text
Keepa Kindle Scan (categories) → kindle_ranking → spike detector → kindle_bsr_alert
                                                    |
                                                    v
                                              Kindle Discovery Inbox
                                                    |
                         Track ----------------------┴------------------- Later
                          |                                            (inbox)
                          v
                    Topic Detail (Kindle-first)
                          |
                          v
                    Daily Brief Watchlist
```"""
    )

st.markdown("### Choose Kindle categories")
st.caption("Pick the specific Kindle bestseller categories you want to track.")
all_cats = get_all_kindle_categories()
if not all_cats:
    st.info("No Kindle categories found. Run Seed Categories in Operations.")
else:
    def _cat_label(c):
        path = c.get("category_path") or ""
        parent = c.get("parent_path") or "Other"
        node = c.get("amazon_node_id") or ""
        if path:
            return f"{path} ({node})"
        return f"{parent} · {c['category_name']} ({node})"

    tracked_ids = [int(c["id"]) for c in all_cats if c.get("tracked")]
    options = [int(c["id"]) for c in all_cats]
    st.caption(
        "Names can repeat across different Kindle branches. We show full paths and unique node IDs."
    )
    selected = st.multiselect(
        "Tracked categories",
        options=options,
        default=tracked_ids,
        format_func=lambda cid: _cat_label(next(x for x in all_cats if int(x["id"]) == int(cid))),
        key="mini_track_categories",
    )
    if st.button("Save categories", use_container_width=True):
        to_track = set(selected) - set(tracked_ids)
        to_untrack = set(tracked_ids) - set(selected)
        if to_track:
            set_categories_tracked(list(to_track), True)
        if to_untrack:
            set_categories_tracked(list(to_untrack), False)
        st.toast("Categories updated.")
        st.rerun()

with st.expander("Warm up Kindle history (mini)", expanded=False):
    st.caption(
        "Quick warm-up for 30+ days of history on a tracked category. "
        "Full category management still lives in Operations."
    )
    tracked_cats = get_tracked_categories()
    if not tracked_cats:
        st.info("No tracked categories yet. Add them in Operations → Admin → Kindle Categories.")
    else:
        cat_options = {f"{c['category_name']} ({c['amazon_node_id']})": c["id"] for c in tracked_cats}
        selected = st.selectbox("Category", list(cat_options.keys()), key="mini_warmup_cat")
        warm_top_n = st.number_input("Top N", min_value=10, max_value=200, value=50, step=10, key="mini_warmup_topn")
        if st.button("Warm up now", type="primary", use_container_width=True):
            run_command(
                [
                    sys.executable,
                    "-m",
                    "scripts.scan_kindle_categories",
                    "--category-id",
                    str(cat_options[selected]),
                    "--top-n",
                    str(int(warm_top_n)),
                ],
                f"Warm up: {selected}",
                filter_fn=lambda line: ("history rows" in line)
                or ("Scanning category" in line)
                or ("complete" in line)
                or ("Done." in line)
                or ("Failed" in line)
                or ("Tokens remaining" in line),
            )
            st.rerun()

st.divider()

status_labels = {
    "New": "new",
    "Later": "investigating",
    "Tracked": "promoted",
    "Dismissed": "dismissed",
}
status_label = st.selectbox(
    "Queue",
    list(status_labels.keys()),
    index=0,
    key="alert_status_label",
)
status_filter = status_labels[status_label]
alerts = get_active_alerts(status_filter)

search = st.text_input(
    "Search",
    value="",
    placeholder="Filter by title/author/ASIN…",
    key="kindle_alert_search",
)
if search.strip():
    s = search.strip().lower()
    alerts = [
        a
        for a in alerts
        if s in (a.get("title") or "").lower()
        or s in (a.get("author") or "").lower()
        or s in (a.get("asin") or "").lower()
    ]

st.caption(
    "Keep Kindle as the entrypoint: **Track** → Topic Detail (dig into other sources when you want). "
    "**Later** saves to your inbox. **Dismiss** removes it from the queue."
)

if not alerts:
    st.info(f"No alerts in '{status_label}'")
else:
    for alert in alerts:
        corr = alert.get("corroboration") or {}
        if not isinstance(corr, dict):
            corr = {}
        corr_platforms = [k for k in corr.keys() if k != "spiking_categories"]

        try:
            card = st.container(border=True)
        except TypeError:
            card = st.container()

        with card:
            header_left, header_right = st.columns([4, 2])
            with header_left:
                title = alert["title"]
                if alert.get("author"):
                    title += f" — {alert['author']}"
                st.markdown(f"**{title}**")
                st.caption(
                    f"{alert.get('category_name', '')} · {alert.get('spike_type') or '?'} · detected {alert.get('detected_date')}"
                )
                st.write(f"Spiking in: {_spiking_in_summary(alert)}")

            with header_right:
                b1, b2 = st.columns(2)
                with b1:
                    st.metric(
                        "BSR now",
                        f"#{int(alert['bsr_current']):,}"
                        if alert.get("bsr_current")
                        else "—",
                    )
                with b2:
                    st.metric(
                        "30d avg",
                        f"#{int(alert['bsr_30d_avg']):,}"
                        if alert.get("bsr_30d_avg")
                        else "—",
                    )
                st.caption(
                    f"KU: {'Yes' if alert.get('kindle_unlimited') else 'No'}"
                    + (
                        f" · price ${float(alert['price_current']):.2f}"
                        if alert.get("price_current")
                        else ""
                    )
                    + (
                        f" · corroboration: {', '.join(corr_platforms)}"
                        if corr_platforms
                        else ""
                    )
                )

            c1, c2, c3, c4 = st.columns([1.2, 1.2, 1.6, 1.6])
            with c1:
                if st.button(
                    "Dismiss",
                    key=f"dismiss_{alert['id']}",
                    use_container_width=True,
                ):
                    execute_write(
                        "UPDATE kindle_bsr_alert SET status = 'dismissed', updated_at = NOW() WHERE id = %s",
                        [alert["id"]],
                    )
                    st.rerun()
            with c2:
                if st.button(
                    "Later",
                    key=f"later_{alert['id']}",
                    use_container_width=True,
                ):
                    execute_write(
                        "UPDATE kindle_bsr_alert SET status = 'investigating', updated_at = NOW() WHERE id = %s",
                        [alert["id"]],
                    )
                    st.rerun()
            if alert.get("topic_id"):
                tid = int(alert["topic_id"])
                with c3:
                    if st.button(
                        "Open Topic",
                        key=f"open_topic_{alert['id']}",
                        type="primary",
                        use_container_width=True,
                    ):
                        st.session_state["selected_topic_id"] = tid
                        st.switch_page("app_pages/topic_detail.py")
                with c4:
                    if st.button(
                        "Auto-Setup",
                        key=f"setup_existing_{alert['id']}",
                        use_container_width=True,
                    ):
                        ok = _run_topic_auto_setup(tid)
                        st.session_state["selected_topic_id"] = tid
                        if ok:
                            st.toast("Auto-setup complete.")
                        else:
                            st.toast(
                                "Auto-setup finished with errors.", icon="⚠️"
                            )
                        st.switch_page("app_pages/topic_detail.py")
            else:
                with c3:
                    if st.button(
                        "Track",
                        key=f"track_{alert['id']}",
                        type="primary",
                        use_container_width=True,
                    ):
                        _track_alert_as_topic(alert, auto_setup=False)
                with c4:
                    if st.button(
                        "Track + Auto-Setup",
                        key=f"track_setup_{alert['id']}",
                        use_container_width=True,
                    ):
                        _track_alert_as_topic(alert, auto_setup=True)

            with st.expander("Details", expanded=False):
                timeline = get_book_bsr_timeline(alert["book_id"], alert["category_id"])
                if timeline:
                    tdf = pd.DataFrame([dict(r) for r in timeline])
                    tdf["snapshot_date"] = pd.to_datetime(tdf["snapshot_date"])
                    tdf["bsr"] = tdf["bsr"].astype(float)

                    has_price = (
                        "price" in tdf.columns and tdf["price"].notna().any()
                    )
                    if has_price:
                        tdf["price"] = tdf["price"].astype(float)
                        fig = make_subplots(
                            rows=2,
                            cols=1,
                            shared_xaxes=True,
                            vertical_spacing=0.08,
                            row_heights=[0.7, 0.3],
                        )
                        fig.add_trace(
                            go.Scatter(
                                x=tdf["snapshot_date"],
                                y=tdf["bsr"],
                                mode="lines",
                                name="BSR",
                                line=dict(color="#FF9900", width=2),
                                hovertemplate="Date: %{x}<br>BSR: #%{y:,.0f}<extra></extra>",
                            ),
                            row=1,
                            col=1,
                        )
                        fig.update_yaxes(
                            title_text="BSR (lower=better)",
                            autorange="reversed",
                            type="log",
                            row=1,
                            col=1,
                        )
                        fig.add_trace(
                            go.Scatter(
                                x=tdf["snapshot_date"],
                                y=tdf["price"],
                                mode="lines",
                                name="Price",
                                line=dict(color="#2ecc71", width=2),
                                hovertemplate="Date: %{x}<br>Price: $%{y:.2f}<extra></extra>",
                            ),
                            row=2,
                            col=1,
                        )
                        fig.update_yaxes(title_text="Price ($)", row=2, col=1)
                        fig.update_layout(
                            height=500,
                            margin=dict(l=0, r=0, t=30, b=0),
                            showlegend=True,
                            legend=dict(orientation="h", yanchor="bottom", y=1.02),
                            plot_bgcolor="rgba(0,0,0,0)",
                            paper_bgcolor="rgba(0,0,0,0)",
                        )
                    else:
                        fig = go.Figure()
                        fig.add_trace(
                            go.Scatter(
                                x=tdf["snapshot_date"],
                                y=tdf["bsr"],
                                mode="lines",
                                name="BSR",
                                line=dict(color="#FF9900", width=2),
                                fill="tozeroy",
                                fillcolor="rgba(255,153,0,0.08)",
                                hovertemplate="Date: %{x}<br>BSR: #%{y:,.0f}<extra></extra>",
                            ),
                        )
                        fig.update_yaxes(
                            title_text="BSR (lower=better)",
                            autorange="reversed",
                            type="log",
                        )
                        fig.update_layout(
                            height=400,
                            margin=dict(l=0, r=0, t=30, b=0),
                            showlegend=False,
                            plot_bgcolor="rgba(0,0,0,0)",
                            paper_bgcolor="rgba(0,0,0,0)",
                        )
                    st.plotly_chart(fig, width="stretch")
                else:
                    st.warning("No BSR timeline data for this book")

                if corr:
                    st.markdown("#### Corroboration")
                    for platform, data in corr.items():
                        with st.expander(
                            platform.replace("_", " ").title(),
                            expanded=(platform == "spiking_categories"),
                        ):
                            st.json(data)
    status_labels = {
        "New": "new",
        "Later": "investigating",
        "Tracked": "promoted",
        "Dismissed": "dismissed",
    }
    status_label = st.selectbox(
        "Queue",
        list(status_labels.keys()),
        index=0,
        key="alert_status_label",
    )
    status_filter = status_labels[status_label]
    alerts = get_active_alerts(status_filter)

    search = st.text_input("Search", value="", placeholder="Filter by title/author/ASIN…", key="kindle_alert_search")
    if search.strip():
        s = search.strip().lower()
        alerts = [
            a
            for a in alerts
            if s in (a.get("title") or "").lower()
            or s in (a.get("author") or "").lower()
            or s in (a.get("asin") or "").lower()
        ]

    st.caption(
        "Keep Kindle as the entrypoint: **Track** → Topic Detail (dig into other sources when you want). "
        "**Later** saves to your inbox. **Dismiss** removes it from the queue."
    )

    if not alerts:
        st.info(f"No alerts in '{status_label}'")
    else:
        for alert in alerts:
            corr = alert.get("corroboration") or {}
            if not isinstance(corr, dict):
                corr = {}
            corr_platforms = [k for k in corr.keys() if k != "spiking_categories"]

            try:
                card = st.container(border=True)
            except TypeError:
                card = st.container()

            with card:
                header_left, header_right = st.columns([4, 2])
                with header_left:
                    title = alert["title"]
                    if alert.get("author"):
                        title += f" — {alert['author']}"
                    st.markdown(f"**{title}**")
                    st.caption(
                        f"{alert.get('category_name', '')} · {alert.get('spike_type') or '?'} · detected {alert.get('detected_date')}"
                    )
                    st.write(f"Spiking in: { _spiking_in_summary(alert) }")

                with header_right:
                    b1, b2 = st.columns(2)
                    with b1:
                        st.metric("BSR now", f"#{int(alert['bsr_current']):,}" if alert.get("bsr_current") else "—")
                    with b2:
                        st.metric(
                            "30d avg",
                            f"#{int(alert['bsr_30d_avg']):,}" if alert.get("bsr_30d_avg") else "—",
                        )
                    st.caption(
                        f"KU: {'Yes' if alert.get('kindle_unlimited') else 'No'}"
                        + (f" · price ${float(alert['price_current']):.2f}" if alert.get("price_current") else "")
                        + (f" · corroboration: {', '.join(corr_platforms)}" if corr_platforms else "")
                    )

                c1, c2, c3, c4 = st.columns([1.2, 1.2, 1.6, 1.6])
                with c1:
                    if st.button("Dismiss", key=f"dismiss_{alert['id']}", use_container_width=True):
                        execute_write(
                            "UPDATE kindle_bsr_alert SET status = 'dismissed', updated_at = NOW() WHERE id = %s",
                            [alert["id"]],
                        )
                        st.rerun()
                with c2:
                    if st.button("Later", key=f"later_{alert['id']}", use_container_width=True):
                        execute_write(
                            "UPDATE kindle_bsr_alert SET status = 'investigating', updated_at = NOW() WHERE id = %s",
                            [alert["id"]],
                        )
                        st.rerun()
                if alert.get("topic_id"):
                    tid = int(alert["topic_id"])
                    with c3:
                        if st.button("Open Topic", key=f"open_topic_{alert['id']}", type="primary", use_container_width=True):
                            st.session_state["selected_topic_id"] = tid
                            st.switch_page("app_pages/topic_detail.py")
                    with c4:
                        if st.button("Auto-Setup", key=f"setup_existing_{alert['id']}", use_container_width=True):
                            ok = _run_topic_auto_setup(tid)
                            st.session_state["selected_topic_id"] = tid
                            if ok:
                                st.toast("Auto-setup complete.")
                            else:
                                st.toast("Auto-setup finished with errors.", icon="⚠️")
                            st.switch_page("app_pages/topic_detail.py")
                else:
                    with c3:
                        if st.button("Track", key=f"track_{alert['id']}", type="primary", use_container_width=True):
                            _track_alert_as_topic(alert, auto_setup=False)
                    with c4:
                        if st.button("Track + Auto-Setup", key=f"track_setup_{alert['id']}", use_container_width=True):
                            _track_alert_as_topic(alert, auto_setup=True)

                with st.expander("Details", expanded=False):
                    timeline = get_book_bsr_timeline(alert["book_id"], alert["category_id"])
                    if timeline:
                        tdf = pd.DataFrame([dict(r) for r in timeline])
                        tdf["snapshot_date"] = pd.to_datetime(tdf["snapshot_date"])
                        tdf["bsr"] = tdf["bsr"].astype(float)

                        has_price = "price" in tdf.columns and tdf["price"].notna().any()
                        if has_price:
                            tdf["price"] = tdf["price"].astype(float)
                            fig = make_subplots(
                                rows=2,
                                cols=1,
                                shared_xaxes=True,
                                vertical_spacing=0.08,
                                row_heights=[0.7, 0.3],
                            )
                            fig.add_trace(
                                go.Scatter(
                                    x=tdf["snapshot_date"],
                                    y=tdf["bsr"],
                                    mode="lines",
                                    name="BSR",
                                    line=dict(color="#FF9900", width=2),
                                    hovertemplate="Date: %{x}<br>BSR: #%{y:,.0f}<extra></extra>",
                                ),
                                row=1,
                                col=1,
                            )
                            fig.update_yaxes(
                                title_text="BSR (lower=better)",
                                autorange="reversed",
                                type="log",
                                row=1,
                                col=1,
                            )
                            fig.add_trace(
                                go.Scatter(
                                    x=tdf["snapshot_date"],
                                    y=tdf["price"],
                                    mode="lines",
                                    name="Price",
                                    line=dict(color="#2ecc71", width=2),
                                    hovertemplate="Date: %{x}<br>Price: $%{y:.2f}<extra></extra>",
                                ),
                                row=2,
                                col=1,
                            )
                            fig.update_yaxes(title_text="Price ($)", row=2, col=1)
                            fig.update_layout(
                                height=500,
                                margin=dict(l=0, r=0, t=30, b=0),
                                showlegend=True,
                                legend=dict(orientation="h", yanchor="bottom", y=1.02),
                                plot_bgcolor="rgba(0,0,0,0)",
                                paper_bgcolor="rgba(0,0,0,0)",
                            )
                        else:
                            fig = go.Figure()
                            fig.add_trace(
                                go.Scatter(
                                    x=tdf["snapshot_date"],
                                    y=tdf["bsr"],
                                    mode="lines",
                                    name="BSR",
                                    line=dict(color="#FF9900", width=2),
                                    fill="tozeroy",
                                    fillcolor="rgba(255,153,0,0.08)",
                                    hovertemplate="Date: %{x}<br>BSR: #%{y:,.0f}<extra></extra>",
                                ),
                            )
                            fig.update_yaxes(
                                title_text="BSR (lower=better)",
                                autorange="reversed",
                                type="log",
                            )
                            fig.update_layout(
                                height=400,
                                margin=dict(l=0, r=0, t=30, b=0),
                                showlegend=False,
                                plot_bgcolor="rgba(0,0,0,0)",
                                paper_bgcolor="rgba(0,0,0,0)",
                            )
                        st.plotly_chart(fig, width="stretch")
                    else:
                        st.warning("No BSR timeline data for this book")

                    if corr:
                        st.markdown("#### Corroboration")
                        for platform, data in corr.items():
                            with st.expander(platform.replace("_", " ").title(), expanded=(platform == "spiking_categories")):
                                st.json(data)

with st.expander("Other discoveries (optional)", expanded=False):
        st.caption("Supplementary sources you can also track (not Kindle-based).")
        try:
            gt_unresolved, yt_unresolved = get_unresolved_discoveries()
            if gt_unresolved:
                st.markdown("#### Google Trends")
                for i, d in enumerate(gt_unresolved[:10]):
                    label = f"{d.get('growth_label', '')} " if d.get('growth_label') else ""
                    col_text, col_btn = st.columns([4, 1])
                    with col_text:
                        st.markdown(f"{label}**{d['topic_title']}** ({d.get('query_category', '')})")
                    with col_btn:
                        if st.button("Track", key=f"gt_promote_{i}"):
                            new_id = create_topic(d["topic_title"])
                            try:
                                execute_write(
                                    """
                                    INSERT INTO topic_watchlist (topic_id, is_active, added_at)
                                    VALUES (%s, TRUE, NOW())
                                    ON CONFLICT (topic_id) DO UPDATE
                                    SET is_active = TRUE
                                    """,
                                    [new_id],
                                )
                            except Exception:
                                pass
                            execute_write(
                                "UPDATE google_trends_discovery SET topic_id = %s WHERE topic_title = %s AND topic_id IS NULL",
                                [new_id, d["topic_title"]],
                            )
                            st.session_state["selected_topic_id"] = new_id
                            st.toast(f"Now tracking: {d['topic_title']}")
                            st.switch_page("app_pages/topic_detail.py")

            if yt_unresolved:
                st.markdown("#### YouTube")
                for i, d in enumerate(yt_unresolved[:10]):
                    col_text, col_btn = st.columns([4, 1])
                    with col_text:
                        st.markdown(f"**{d['topic_title'][:60]}** ({d.get('query_category', '')})")
                    with col_btn:
                        if st.button("Track", key=f"yt_promote_{i}"):
                            new_id = create_topic(d["topic_title"][:120])
                            try:
                                execute_write(
                                    """
                                    INSERT INTO topic_watchlist (topic_id, is_active, added_at)
                                    VALUES (%s, TRUE, NOW())
                                    ON CONFLICT (topic_id) DO UPDATE
                                    SET is_active = TRUE
                                    """,
                                    [new_id],
                                )
                            except Exception:
                                pass
                            st.session_state["selected_topic_id"] = new_id
                            st.toast(f"Now tracking: {d['topic_title'][:60]}")
                            st.switch_page("app_pages/topic_detail.py")

            if not gt_unresolved and not yt_unresolved:
                st.info("No unresolved discoveries. Run the pipeline to detect new trends.")
        except Exception:
            st.caption("Run the pipeline to see discoveries")
