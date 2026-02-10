import streamlit as st


SOURCE_COLORS = {
    "google_trends": "#4285F4",
    "youtube": "#FF0000",
    "reddit": "#FF4500",
    "kindle": "#FF9900",
    "tiktok": "#000000",
    "trade_press": "#6B7280",
}

SOURCE_LABELS = {
    "google_trends": "Google",
    "youtube": "YouTube",
    "reddit": "Reddit",
    "kindle": "Kindle",
    "tiktok": "TikTok",
    "trade_press": "Trade",
}


def render_velocity_badges(velocities: dict):
    badges = []
    for source, label in SOURCE_LABELS.items():
        velocity = velocities.get(source)
        color = SOURCE_COLORS[source]
        if velocity is not None and velocity > 25:
            opacity = min(velocity / 100, 1.0)
            badges.append(
                f'<span style="background-color:{color};opacity:{opacity};color:white;'
                f'padding:3px 10px;border-radius:12px;margin:2px;font-size:13px;'
                f'font-weight:bold;">{label} {velocity:.0f}</span>'
            )
        else:
            badges.append(
                f'<span style="background-color:#e0e0e0;color:#999;'
                f'padding:3px 10px;border-radius:12px;margin:2px;font-size:13px;">'
                f'{label}</span>'
            )
    st.markdown(" ".join(badges), unsafe_allow_html=True)


def render_platform_count(count: int, total: int = 6):
    filled = "●" * count
    empty = "○" * (total - count)
    st.markdown(f"**Platforms:** {filled}{empty} ({count}/{total})")
