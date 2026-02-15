import streamlit as st


ALERT_STYLES = {
    "score_spike": {"icon": "^", "color": "#e74c3c", "bg": "#fdf2f2"},
    "new_platform": {"icon": "+", "color": "#2ecc71", "bg": "#f0fdf4"},
    "breakout": {"icon": "!", "color": "#f39c12", "bg": "#fffbeb"},
    "new_top5": {"icon": "*", "color": "#3498db", "bg": "#eff6ff"},
}


def render_alert_card(alert):
    style = ALERT_STYLES.get(alert["type"], ALERT_STYLES["score_spike"])
    st.markdown(
        f"""
        <div style="
            background-color: {style['bg']};
            border-left: 4px solid {style['color']};
            padding: 12px 16px;
            margin-bottom: 8px;
            border-radius: 4px;
        ">
            <span style="font-weight:600; color: {style['color']};">{alert['headline']}</span>
            <br/>
            <span style="color: #666; font-size: 0.9em;">{alert['detail']}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_alerts_section(alerts):
    if not alerts:
        return
    with st.expander(f"Alerts ({len(alerts)})", expanded=True):
        for alert in alerts:
            render_alert_card(alert)
