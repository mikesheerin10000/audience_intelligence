import json

import streamlit as st
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import pandas as pd

from db.connection import execute_query, execute_write
from engine.topic_resolver import create_topic

st.title("Kindle Discovery")
st.caption("Detect organic BSR spikes in Kindle subcategories and promote promising books to tracked topics.")

with st.expander("How does this work?", expanded=False):
    st.markdown(
        "The scanner monitors Kindle bestseller lists for **organic BSR spikes** -- books "
        "rising rapidly in rank without price drops or heavy promotion.\n\n"
        "- **New** alerts need triage. Check the BSR chart and cross-platform signals.\n"
        "- **Investigate** marks an alert for deeper research.\n"
        "- **Promote to Topic** creates a tracked topic with the book's ASIN pre-configured, "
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


def get_category_stats():
    return execute_query(
        """
        SELECT kc.id, kc.category_name, kc.amazon_node_id,
               COUNT(DISTINCT kr.book_id) as books_tracked,
               COUNT(DISTINCT CASE WHEN kr.snapshot_date >= CURRENT_DATE - INTERVAL '7 days'
                     THEN kr.book_id END) as books_recent,
               MAX(kr.snapshot_date) as last_scan
        FROM kindle_category kc
        LEFT JOIN kindle_ranking kr ON kr.category_id = kc.id
        WHERE kc.tracked = TRUE
        GROUP BY kc.id, kc.category_name, kc.amazon_node_id
        ORDER BY kc.category_name
        """,
    )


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
col2.metric("Investigating", counts.get("investigating", 0))
col3.metric("Promoted", counts.get("promoted", 0))
col4.metric("Dismissed", counts.get("dismissed", 0))

st.divider()

# Tabs
tab_alerts, tab_categories = st.tabs(["Active Alerts", "Category Overview"])

with tab_alerts:
    status_filter = st.selectbox("Status", ["new", "investigating", "promoted", "dismissed"],
                                 index=0, key="alert_status")
    alerts = get_active_alerts(status_filter)

    if not alerts:
        st.info(f"No alerts with status '{status_filter}'")
    else:
        rows = []
        for a in alerts:
            corr = a.get("corroboration") or {}
            if not isinstance(corr, dict):
                corr = {}
            spiking_cats = corr.pop("spiking_categories", [])
            corr_platforms = list(corr.keys())
            cat_summary = ", ".join(c["category"] for c in spiking_cats[:3]) if spiking_cats else a["category_name"]
            rows.append({
                "Title": a["title"],
                "Author": a["author"] or "",
                "Spiking In": cat_summary,
                "ASIN": a["asin"],
                "BSR Now": f"#{a['bsr_current']:,}" if a["bsr_current"] else "?",
                "BSR 30d Avg": f"#{int(a['bsr_30d_avg']):,}" if a["bsr_30d_avg"] else "?",
                "Improvement": f"{float(a['bsr_improvement']):.0%}" if a["bsr_improvement"] else "?",
                "Type": a["spike_type"] or "?",
                "Price": f"${float(a['price_current']):.2f}" if a["price_current"] else "?",
                "KU": "Yes" if a["kindle_unlimited"] else "No",
                "Corroboration": ", ".join(corr_platforms) if corr_platforms else "none",
                "Detected": str(a["detected_date"]),
            })

        df = pd.DataFrame(rows)
        st.dataframe(df, hide_index=True, width="stretch")

        # Book drill-down
        st.markdown("### Book Drill-Down")
        book_options = {f"{a['title']} ({a['asin']})": a for a in alerts}
        selected = st.selectbox("Select book", list(book_options.keys()), key="drill_down")
        if selected:
            alert = book_options[selected]
            timeline = get_book_bsr_timeline(alert["book_id"], alert["category_id"])

            if timeline:
                tdf = pd.DataFrame([dict(r) for r in timeline])
                tdf["snapshot_date"] = pd.to_datetime(tdf["snapshot_date"])
                tdf["bsr"] = tdf["bsr"].astype(float)

                has_price = "price" in tdf.columns and tdf["price"].notna().any()

                if has_price:
                    tdf["price"] = tdf["price"].astype(float)
                    fig = make_subplots(
                        rows=2, cols=1, shared_xaxes=True,
                        vertical_spacing=0.08,
                        row_heights=[0.7, 0.3],
                    )
                    fig.add_trace(
                        go.Scatter(
                            x=tdf["snapshot_date"], y=tdf["bsr"],
                            mode="lines", name="BSR",
                            line=dict(color="#FF9900", width=2),
                            hovertemplate="Date: %{x}<br>BSR: #%{y:,.0f}<extra></extra>",
                        ), row=1, col=1,
                    )
                    fig.update_yaxes(
                        title_text="BSR (lower=better)", autorange="reversed",
                        type="log", row=1, col=1,
                    )
                    fig.add_trace(
                        go.Scatter(
                            x=tdf["snapshot_date"], y=tdf["price"],
                            mode="lines", name="Price",
                            line=dict(color="#2ecc71", width=2),
                            hovertemplate="Date: %{x}<br>Price: $%{y:.2f}<extra></extra>",
                        ), row=2, col=1,
                    )
                    fig.update_yaxes(title_text="Price ($)", row=2, col=1)
                    fig.update_layout(
                        height=500, margin=dict(l=0, r=0, t=30, b=0),
                        showlegend=True,
                        legend=dict(orientation="h", yanchor="bottom", y=1.02),
                        plot_bgcolor="rgba(0,0,0,0)",
                        paper_bgcolor="rgba(0,0,0,0)",
                    )
                else:
                    fig = go.Figure()
                    fig.add_trace(
                        go.Scatter(
                            x=tdf["snapshot_date"], y=tdf["bsr"],
                            mode="lines", name="BSR",
                            line=dict(color="#FF9900", width=2),
                            fill="tozeroy", fillcolor="rgba(255,153,0,0.08)",
                            hovertemplate="Date: %{x}<br>BSR: #%{y:,.0f}<extra></extra>",
                        ),
                    )
                    fig.update_yaxes(
                        title_text="BSR (lower=better)", autorange="reversed", type="log",
                    )
                    fig.update_layout(
                        height=400, margin=dict(l=0, r=0, t=30, b=0),
                        showlegend=False,
                        plot_bgcolor="rgba(0,0,0,0)",
                        paper_bgcolor="rgba(0,0,0,0)",
                    )

                st.plotly_chart(fig, width="stretch")

                # Corroboration details
                corr = alert.get("corroboration") or {}
                if isinstance(corr, dict) and corr:
                    st.markdown("#### Cross-Platform Signals")
                    for platform, data in corr.items():
                        with st.expander(platform.replace("_", " ").title()):
                            st.json(data)
            else:
                st.warning("No BSR timeline data for this book")

            # Action buttons
            st.markdown("---")
            cols = st.columns(4)
            with cols[0]:
                if st.button("Dismiss", key=f"dismiss_{alert['asin']}"):
                    execute_write(
                        "UPDATE kindle_bsr_alert SET status = 'dismissed', updated_at = NOW() WHERE id = %s",
                        [alert["id"]],
                    )
                    st.rerun()
            with cols[1]:
                if st.button("Investigate", key=f"investigate_{alert['asin']}"):
                    execute_write(
                        "UPDATE kindle_bsr_alert SET status = 'investigating', updated_at = NOW() WHERE id = %s",
                        [alert["id"]],
                    )
                    st.rerun()
            with cols[2]:
                if st.button("Promote to Topic", key=f"promote_{alert['asin']}"):
                    topic_id = create_topic(alert["title"], category="Books")
                    asin_config = {alert["asin"]: alert["title"]}
                    execute_write(
                        """UPDATE topic
                           SET source_config = COALESCE(source_config, '{}'::jsonb)
                               || jsonb_build_object('keepa', jsonb_build_object('asins', %s::jsonb))
                           WHERE id = %s""",
                        [json.dumps(asin_config), topic_id],
                    )
                    execute_write(
                        "UPDATE kindle_bsr_alert SET status = 'promoted', topic_id = %s, updated_at = NOW() WHERE id = %s",
                        [topic_id, alert["id"]],
                    )
                    st.session_state["selected_topic_id"] = topic_id
                    st.toast(f"Promoted to topic: {alert['title']}")
                    st.switch_page("app_pages/topic_detail.py")

with tab_categories:
    cat_stats = get_category_stats()
    if not cat_stats:
        st.info("No tracked categories found. Seed categories from the Operations page.")
        st.page_link("app_pages/operations.py", label="Go to Operations", icon="🔧")
    else:
        cat_rows = []
        for c in cat_stats:
            cat_rows.append({
                "Category": c["category_name"],
                "Node ID": c["amazon_node_id"],
                "Books Tracked": c["books_tracked"],
                "Active (7d)": c["books_recent"],
                "Last Scan": str(c["last_scan"]) if c["last_scan"] else "never",
            })
        st.dataframe(pd.DataFrame(cat_rows), hide_index=True, width="stretch")
