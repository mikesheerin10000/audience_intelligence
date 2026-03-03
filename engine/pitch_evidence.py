import json
import logging
from datetime import date, datetime

from db.connection import execute_query, execute_write

logger = logging.getLogger(__name__)


def _serialize(obj):
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if hasattr(obj, "__float__"):
        return float(obj)
    return str(obj)


def _fmt_number(val):
    if val is None:
        return "N/A"
    try:
        num = float(val)
        if num >= 1_000_000:
            return f"{num / 1_000_000:.1f}M"
        if num >= 1_000:
            return f"{num / 1_000:.1f}K"
        if num == int(num):
            return f"{int(num):,}"
        return f"{num:.2f}"
    except (TypeError, ValueError):
        return str(val)


def _load_topic(topic_id):
    rows = execute_query("SELECT * FROM topic WHERE id = %s", (topic_id,))
    return dict(rows[0]) if rows else None


def _load_scores(topic_id):
    return execute_query(
        """
        SELECT * FROM topic_score
        WHERE topic_id = %s
        ORDER BY score_date DESC
        LIMIT 30
        """,
        (topic_id,),
    )


def _load_signals(topic_id):
    return execute_query(
        """
        SELECT source, metric_name, metric_value, metadata, snapshot_date
        FROM signal_snapshot
        WHERE topic_id = %s
        ORDER BY snapshot_date DESC
        LIMIT 200
        """,
        (topic_id,),
    )


def _load_youtube(topic_id):
    return execute_query(
        """
        SELECT video_title, channel_title, view_count, like_count,
               comment_count, publish_date, tags
        FROM youtube_discovery
        WHERE topic_id = %s
        ORDER BY view_count DESC NULLS LAST
        LIMIT 25
        """,
        (topic_id,),
    )


def _load_reddit(topic_id):
    return execute_query(
        """
        SELECT rc.subreddit, rc.display_name, rc.description,
               rs.subscribers, rs.active_users, rs.posts_24h,
               rs.comments_24h, rs.avg_post_score, rs.snapshot_date
        FROM reddit_community rc
        LEFT JOIN reddit_snapshot rs ON rs.community_id = rc.id
            AND rs.snapshot_date = (
                SELECT MAX(snapshot_date)
                FROM reddit_snapshot
                WHERE community_id = rc.id
            )
        WHERE rc.topic_id = %s
        ORDER BY rs.subscribers DESC NULLS LAST
        """,
        (topic_id,),
    )


def _load_kindle(topic_id):
    return execute_query(
        """
        SELECT kb.title, kb.author, kb.star_rating, kb.review_count,
               kb.kindle_unlimited, kr.rank_position, kr.bsr,
               kc.category_name, kc.category_path, kr.snapshot_date
        FROM kindle_ranking kr
        JOIN kindle_book kb ON kb.id = kr.book_id
        JOIN kindle_category kc ON kc.id = kr.category_id
        WHERE kc.topic_id = %s
          AND kr.snapshot_date = (
              SELECT MAX(snapshot_date)
              FROM kindle_ranking kr2
              JOIN kindle_category kc2 ON kc2.id = kr2.category_id
              WHERE kc2.topic_id = %s
          )
        ORDER BY kr.rank_position ASC
        LIMIT 20
        """,
        (topic_id, topic_id),
    )


def _load_profile(topic_id):
    rows = execute_query(
        """
        SELECT profile_json, generated_at, model_used, prompt_version
        FROM fandom_profile
        WHERE topic_id = %s
        """,
        (topic_id,),
    )
    return dict(rows[0]) if rows else None


def _load_adaptations(topic_id):
    return execute_query(
        """
        SELECT signal_type, title, network_or_platform, source_url,
               source_name, published_date, summary
        FROM adaptation_signal
        WHERE topic_id = %s
        ORDER BY published_date DESC NULLS LAST
        """,
        (topic_id,),
    )


def _build_executive_summary(topic, profile, latest_score):
    lines = []
    lines.append("# Executive Summary")
    lines.append("")
    lines.append(f"**Topic:** {topic['display_name']}")
    if topic.get("category"):
        lines.append(f"**Category:** {topic['category']}")
    if topic.get("subcategory"):
        lines.append(f"**Subcategory:** {topic['subcategory']}")
    lines.append(f"**Status:** {topic.get('status', 'Unknown')}")
    lines.append("")

    if latest_score:
        lines.append(
            f"**Composite Score:** {_fmt_number(latest_score.get('composite_score'))}"
        )
        lines.append(f"**Rank:** #{latest_score.get('composite_rank', 'N/A')}")
        lines.append(f"**Platforms Active:** {latest_score.get('platform_count', 0)}")
        if latest_score.get("score_7d_change") is not None:
            change = float(latest_score["score_7d_change"])
            direction = "+" if change >= 0 else ""
            lines.append(f"**7-Day Change:** {direction}{change:.2f}")
        if latest_score.get("score_30d_change") is not None:
            change = float(latest_score["score_30d_change"])
            direction = "+" if change >= 0 else ""
            lines.append(f"**30-Day Change:** {direction}{change:.2f}")
        lines.append("")

    if profile:
        pj = profile.get("profile_json", {})
        if isinstance(pj, str):
            try:
                pj = json.loads(pj)
            except json.JSONDecodeError:
                pj = {}
        if pj.get("summary"):
            lines.append(f"> {pj['summary']}")
            lines.append("")
        if pj.get("pitch_hook"):
            lines.append(f"**Pitch Hook:** *{pj['pitch_hook']}*")
            lines.append("")
        if pj.get("why_growing"):
            lines.append(f"**Why Growing:** {pj['why_growing']}")
            lines.append("")

    return "\n".join(lines)


def _build_signal_dashboard(scores):
    lines = []
    lines.append("# Cross-Platform Signal Dashboard")
    lines.append("")

    if not scores:
        lines.append("*No scoring data available.*")
        return "\n".join(lines)

    lines.append(
        "| Date | Composite | Rank | GT Velocity | YT Velocity | Reddit | Kindle | TikTok | Platforms |"
    )
    lines.append(
        "|------|-----------|------|-------------|-------------|--------|--------|--------|-----------|"
    )

    for s in scores[:10]:
        lines.append(
            f"| {s.get('score_date', 'N/A')} "
            f"| {_fmt_number(s.get('composite_score'))} "
            f"| #{s.get('composite_rank', 'N/A')} "
            f"| {_fmt_number(s.get('google_trends_velocity'))} "
            f"| {_fmt_number(s.get('youtube_velocity'))} "
            f"| {_fmt_number(s.get('reddit_velocity'))} "
            f"| {_fmt_number(s.get('kindle_velocity'))} "
            f"| {_fmt_number(s.get('tiktok_velocity'))} "
            f"| {s.get('platform_count', 0)} |"
        )

    lines.append("")
    return "\n".join(lines)


def _build_google_trends_section(signals):
    lines = []
    lines.append("# Google Trends Data")
    lines.append("")

    gt_signals = [s for s in signals if s["source"] == "google_trends"]
    if not gt_signals:
        lines.append("*No Google Trends data available.*")
        return "\n".join(lines)

    by_metric = {}
    for s in gt_signals:
        metric = s["metric_name"]
        if metric not in by_metric:
            by_metric[metric] = []
        by_metric[metric].append(s)

    for metric, entries in sorted(by_metric.items()):
        lines.append(f"### {metric.replace('_', ' ').title()}")
        lines.append("")
        for entry in entries[:10]:
            lines.append(
                f"- **{entry['snapshot_date']}:** {_fmt_number(entry['metric_value'])}"
            )
        lines.append("")

    return "\n".join(lines)


def _build_youtube_section(youtube_videos):
    lines = []
    lines.append("# YouTube Landscape")
    lines.append("")

    if not youtube_videos:
        lines.append("*No YouTube data available.*")
        return "\n".join(lines)

    lines.append(f"**Total videos tracked:** {len(youtube_videos)}")
    lines.append("")

    total_views = sum(v.get("view_count", 0) or 0 for v in youtube_videos)
    total_likes = sum(v.get("like_count", 0) or 0 for v in youtube_videos)
    total_comments = sum(v.get("comment_count", 0) or 0 for v in youtube_videos)

    lines.append(f"**Aggregate Views:** {_fmt_number(total_views)}")
    lines.append(f"**Aggregate Likes:** {_fmt_number(total_likes)}")
    lines.append(f"**Aggregate Comments:** {_fmt_number(total_comments)}")
    lines.append("")

    unique_channels = set()
    for v in youtube_videos:
        if v.get("channel_title"):
            unique_channels.add(v["channel_title"])
    lines.append(f"**Unique Channels:** {len(unique_channels)}")
    lines.append("")

    lines.append("### Top Videos")
    lines.append("")
    lines.append("| Video | Channel | Views | Likes | Comments | Published |")
    lines.append("|-------|---------|-------|-------|----------|-----------|")

    for v in youtube_videos[:15]:
        title = v.get("video_title", "Unknown")
        if len(title) > 60:
            title = title[:57] + "..."
        pub = v.get("publish_date", "N/A")
        if isinstance(pub, (datetime, date)):
            pub = pub.strftime("%Y-%m-%d")
        lines.append(
            f"| {title} "
            f"| {v.get('channel_title', 'N/A')} "
            f"| {_fmt_number(v.get('view_count'))} "
            f"| {_fmt_number(v.get('like_count'))} "
            f"| {_fmt_number(v.get('comment_count'))} "
            f"| {pub} |"
        )

    lines.append("")
    return "\n".join(lines)


def _build_reddit_section(reddit_communities):
    lines = []
    lines.append("# Reddit Communities")
    lines.append("")

    if not reddit_communities:
        lines.append("*No Reddit community data available.*")
        return "\n".join(lines)

    total_subs = sum(r.get("subscribers", 0) or 0 for r in reddit_communities)
    lines.append(f"**Total Communities:** {len(reddit_communities)}")
    lines.append(f"**Combined Subscribers:** {_fmt_number(total_subs)}")
    lines.append("")

    lines.append(
        "| Subreddit | Subscribers | Active Users | Posts/24h | Comments/24h | Avg Score |"
    )
    lines.append(
        "|-----------|-------------|--------------|-----------|--------------|-----------|"
    )

    for rc in reddit_communities:
        lines.append(
            f"| r/{rc.get('subreddit', 'N/A')} "
            f"| {_fmt_number(rc.get('subscribers'))} "
            f"| {_fmt_number(rc.get('active_users'))} "
            f"| {_fmt_number(rc.get('posts_24h'))} "
            f"| {_fmt_number(rc.get('comments_24h'))} "
            f"| {_fmt_number(rc.get('avg_post_score'))} |"
        )

    lines.append("")

    for rc in reddit_communities:
        if rc.get("description"):
            lines.append(f"**r/{rc['subreddit']}:** {rc['description'][:300]}")
            lines.append("")

    return "\n".join(lines)


def _build_kindle_section(kindle_data):
    lines = []
    lines.append("# Kindle/Audible IP")
    lines.append("")

    if not kindle_data:
        lines.append("*No Kindle/Audible data available.*")
        return "\n".join(lines)

    lines.append(f"**Books Tracked:** {len(kindle_data)}")
    lines.append("")

    lines.append("| Rank | Title | Author | Rating | Reviews | Category | KU |")
    lines.append("|------|-------|--------|--------|---------|----------|----|")

    for kb in kindle_data:
        title = kb.get("title", "Unknown")
        if len(title) > 50:
            title = title[:47] + "..."
        ku = "Yes" if kb.get("kindle_unlimited") else "No"
        lines.append(
            f"| #{kb.get('rank_position', '?')} "
            f"| {title} "
            f"| {kb.get('author', 'N/A')} "
            f"| {kb.get('star_rating', 'N/A')} "
            f"| {_fmt_number(kb.get('review_count'))} "
            f"| {kb.get('category_name', 'N/A')} "
            f"| {ku} |"
        )

    lines.append("")
    return "\n".join(lines)


def _build_competitive_section(adaptations):
    lines = []
    lines.append("# Competitive Landscape")
    lines.append("")

    if not adaptations:
        lines.append(
            "*No existing adaptation signals detected -- white space opportunity.*"
        )
        return "\n".join(lines)

    lines.append(f"**Existing Signals:** {len(adaptations)}")
    lines.append("")

    for sig in adaptations:
        lines.append(
            f"### {sig.get('title', 'Untitled')} ({sig.get('signal_type', 'Unknown')})"
        )
        lines.append("")
        if sig.get("network_or_platform"):
            lines.append(f"**Platform/Network:** {sig['network_or_platform']}")
        if sig.get("published_date"):
            lines.append(f"**Date:** {sig['published_date']}")
        if sig.get("source_name"):
            lines.append(f"**Source:** {sig['source_name']}")
        if sig.get("summary"):
            lines.append(f"{sig['summary']}")
        if sig.get("source_url"):
            lines.append(f"[Link]({sig['source_url']})")
        lines.append("")

    return "\n".join(lines)


def _build_comparable_shows_section(profile):
    lines = []
    lines.append("# Comparable Shows")
    lines.append("")

    if not profile:
        lines.append("*No fandom profile generated yet. Run fandom_profiler first.*")
        return "\n".join(lines)

    pj = profile.get("profile_json", {})
    if isinstance(pj, str):
        try:
            pj = json.loads(pj)
        except json.JSONDecodeError:
            pj = {}

    tv_potential = pj.get("tv_adaptation_potential", {})

    if tv_potential.get("comparable_shows"):
        lines.append("### Comparable Shows")
        for show in tv_potential["comparable_shows"]:
            lines.append(f"- {show}")
        lines.append("")

    if tv_potential.get("format_suggestions"):
        lines.append("### Suggested Formats")
        for fmt in tv_potential["format_suggestions"]:
            lines.append(f"- {fmt}")
        lines.append("")

    if tv_potential.get("format_rationale"):
        lines.append(f"**Rationale:** {tv_potential['format_rationale']}")
        lines.append("")

    if tv_potential.get("unique_angle"):
        lines.append(f"**Unique Angle:** {tv_potential['unique_angle']}")
        lines.append("")

    if tv_potential.get("risk_factors"):
        lines.append("### Risk Factors")
        for risk in tv_potential["risk_factors"]:
            lines.append(f"- {risk}")
        lines.append("")

    community = pj.get("community_characteristics", {})
    if community:
        lines.append("### Audience Profile")
        if community.get("passion_level"):
            lines.append(f"- **Passion Level:** {community['passion_level']}")
        if community.get("age_skew"):
            lines.append(f"- **Age Skew:** {community['age_skew']}")
        if community.get("gender_skew"):
            lines.append(f"- **Gender Skew:** {community['gender_skew']}")
        if community.get("geographic_concentration"):
            lines.append(
                f"- **Geographic Concentration:** {community['geographic_concentration']}"
            )
        if community.get("content_creation"):
            lines.append(f"- **Content Creation:** {community['content_creation']}")
        lines.append("")

    if pj.get("key_creators"):
        lines.append("### Key Creators")
        for creator in pj["key_creators"]:
            lines.append(f"- {creator}")
        lines.append("")

    if pj.get("adaptable_ip"):
        lines.append("### Adaptable IP")
        for ip in pj["adaptable_ip"]:
            lines.append(f"- {ip}")
        lines.append("")

    if len(lines) <= 2:
        lines.append("*Profile does not contain adaptation analysis data.*")

    return "\n".join(lines)


def _build_raw_appendix(signals):
    lines = []
    lines.append("# Raw Data Appendix")
    lines.append("")

    if not signals:
        lines.append("*No raw signal data available.*")
        return "\n".join(lines)

    by_source = {}
    for s in signals:
        src = s["source"]
        if src not in by_source:
            by_source[src] = []
        by_source[src].append(s)

    for source in sorted(by_source.keys()):
        entries = by_source[source]
        lines.append(f"## {source.replace('_', ' ').title()}")
        lines.append("")
        lines.append("| Date | Metric | Value |")
        lines.append("|------|--------|-------|")

        for entry in entries:
            lines.append(
                f"| {entry['snapshot_date']} "
                f"| {entry['metric_name']} "
                f"| {_fmt_number(entry['metric_value'])} |"
            )
        lines.append("")

    return "\n".join(lines)


def generate_pitch_export(topic_id):
    logger.info("Generating pitch export for topic_id=%s", topic_id)

    topic = _load_topic(topic_id)
    if topic is None:
        logger.error("Topic not found: topic_id=%s", topic_id)
        return None

    scores = _load_scores(topic_id)
    signals = _load_signals(topic_id)
    youtube_videos = _load_youtube(topic_id)
    reddit_communities = _load_reddit(topic_id)
    kindle_data = _load_kindle(topic_id)
    profile = _load_profile(topic_id)
    adaptations = _load_adaptations(topic_id)

    latest_score = dict(scores[0]) if scores else None

    sections = []

    header = f'---\ntitle: "Pitch Evidence: {topic["display_name"]}"\n'
    header += f'generated: "{datetime.utcnow().isoformat()}Z"\n'
    header += f"topic_id: {topic_id}\n---\n"
    sections.append(header)

    sections.append(_build_executive_summary(topic, profile, latest_score))
    sections.append(_build_signal_dashboard(scores))
    sections.append(_build_google_trends_section(signals))
    sections.append(_build_youtube_section(youtube_videos))
    sections.append(_build_reddit_section(reddit_communities))
    sections.append(_build_kindle_section(kindle_data))
    sections.append(_build_competitive_section(adaptations))
    sections.append(_build_comparable_shows_section(profile))
    sections.append(_build_raw_appendix(signals))

    markdown = "\n---\n\n".join(sections)

    export_data = {
        "topic_id": topic_id,
        "topic_name": topic["display_name"],
        "generated_at": datetime.utcnow().isoformat(),
        "sections": [
            "executive_summary",
            "cross_platform_signal_dashboard",
            "google_trends_data",
            "youtube_landscape",
            "reddit_communities",
            "kindle_audible_ip",
            "competitive_landscape",
            "comparable_shows",
            "raw_data_appendix",
        ],
        "markdown": markdown,
    }

    execute_write(
        """
        INSERT INTO pitch_export (topic_id, export_json, format, created_at)
        VALUES (%s, %s, %s, NOW())
        """,
        (topic_id, json.dumps(export_data, default=_serialize), "markdown"),
    )

    logger.info("Pitch export stored for topic_id=%s", topic_id)
    return markdown
