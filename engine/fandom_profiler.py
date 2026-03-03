import json
import logging
from datetime import date, datetime

from openai import APIError, OpenAI

from config.settings import OPENROUTER_API_KEY
from db.connection import execute_query, execute_write

logger = logging.getLogger(__name__)

MODEL = "anthropic/claude-sonnet-4.5"
PROMPT_VERSION = "v1.0"

PROFILE_SCHEMA_DESCRIPTION = """
Return a JSON object with exactly this structure:
{
  "summary": "2-3 sentence overview of this fandom/topic and its cultural moment",
  "why_growing": "Explanation of growth drivers and catalysts",
  "community_characteristics": {
    "passion_level": "low | medium | high | intense",
    "content_creation": "Description of fan-created content types and volume",
    "age_skew": "e.g. 18-34, Gen Z, Millennial, broad",
    "gender_skew": "e.g. female-skewing, male-skewing, balanced",
    "geographic_concentration": "e.g. US-dominant, global, UK/US, East Asia"
  },
  "tv_adaptation_potential": {
    "format_suggestions": ["list of TV format ideas e.g. docuseries, scripted drama, competition"],
    "format_rationale": "Why these formats fit this fandom",
    "comparable_shows": ["list of existing shows that serve similar audiences"],
    "unique_angle": "What makes this fandom different from what is already on TV",
    "risk_factors": ["list of potential risks or challenges for adaptation"]
  },
  "key_creators": ["Notable creators, influencers, or experts in this space"],
  "adaptable_ip": ["Specific books, podcasts, channels, or properties that could be adapted"],
  "platform_breakdown": {
    "google_trends": "Summary of search interest trends",
    "youtube": "Summary of YouTube content landscape",
    "reddit": "Summary of Reddit community activity",
    "kindle": "Summary of book/publishing landscape"
  },
  "pitch_hook": "One compelling sentence a TV executive would remember"
}
"""


def _gather_topic_data(topic_id):
    topic_rows = execute_query("SELECT * FROM topic WHERE id = %s", (topic_id,))
    if not topic_rows:
        return None

    topic = dict(topic_rows[0])

    scores = execute_query(
        """
        SELECT * FROM topic_score
        WHERE topic_id = %s
        ORDER BY score_date DESC
        LIMIT 5
        """,
        (topic_id,),
    )

    signals = execute_query(
        """
        SELECT source, metric_name, metric_value, metadata, snapshot_date
        FROM signal_snapshot
        WHERE topic_id = %s
        ORDER BY snapshot_date DESC
        LIMIT 100
        """,
        (topic_id,),
    )

    youtube_videos = execute_query(
        """
        SELECT video_title, channel_title, view_count, like_count,
               comment_count, publish_date, tags
        FROM youtube_discovery
        WHERE topic_id = %s
        ORDER BY view_count DESC NULLS LAST
        LIMIT 20
        """,
        (topic_id,),
    )

    reddit_communities = execute_query(
        """
        SELECT rc.subreddit, rc.display_name, rc.description,
               rs.subscribers, rs.active_users, rs.posts_24h, rs.comments_24h
        FROM reddit_community rc
        LEFT JOIN reddit_snapshot rs ON rs.community_id = rc.id
            AND rs.snapshot_date = (
                SELECT MAX(snapshot_date)
                FROM reddit_snapshot
                WHERE community_id = rc.id
            )
        WHERE rc.topic_id = %s
        """,
        (topic_id,),
    )

    kindle_data = execute_query(
        """
        SELECT kb.title, kb.author, kb.star_rating, kb.review_count,
               kr.rank_position, kc.category_name, kc.category_path
        FROM kindle_ranking kr
        JOIN kindle_book kb ON kb.id = kr.book_id
        JOIN kindle_category kc ON kc.id = kr.category_id
        WHERE kc.topic_id = %s
        ORDER BY kr.rank_position ASC
        LIMIT 20
        """,
        (topic_id,),
    )

    adaptation_signals = execute_query(
        """
        SELECT signal_type, title, network_or_platform, source_url,
               published_date, summary
        FROM adaptation_signal
        WHERE topic_id = %s
        ORDER BY published_date DESC NULLS LAST
        """,
        (topic_id,),
    )

    return {
        "topic": topic,
        "scores": [dict(r) for r in scores],
        "signals": [dict(r) for r in signals],
        "youtube_videos": [dict(r) for r in youtube_videos],
        "reddit_communities": [dict(r) for r in reddit_communities],
        "kindle_data": [dict(r) for r in kindle_data],
        "adaptation_signals": [dict(r) for r in adaptation_signals],
    }


def _serialize_for_prompt(obj):
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if hasattr(obj, "__float__"):
        return float(obj)
    return str(obj)


def _build_prompt(data):
    topic = data["topic"]

    sections = []
    sections.append(f"TOPIC: {topic['display_name']}")
    sections.append(f"Category: {topic.get('category', 'Unknown')}")
    if topic.get("description"):
        sections.append(f"Description: {topic['description']}")
    if topic.get("aliases"):
        sections.append(f"Also known as: {', '.join(topic['aliases'])}")

    if data["scores"]:
        sections.append("\n--- SCORING DATA ---")
        for score in data["scores"]:
            sections.append(json.dumps(score, default=_serialize_for_prompt))

    if data["signals"]:
        sections.append("\n--- CROSS-PLATFORM SIGNALS (recent snapshots) ---")
        by_source = {}
        for sig in data["signals"]:
            src = sig["source"]
            if src not in by_source:
                by_source[src] = []
            by_source[src].append(sig)
        for source, sigs in by_source.items():
            sections.append(f"\n[{source.upper()}]")
            for sig in sigs[:15]:
                sections.append(
                    f"  {sig['metric_name']}: {sig['metric_value']} "
                    f"(date={sig['snapshot_date']})"
                )

    if data["youtube_videos"]:
        sections.append("\n--- TOP YOUTUBE VIDEOS ---")
        for v in data["youtube_videos"]:
            sections.append(
                f'  "{v["video_title"]}" by {v.get("channel_title", "Unknown")} '
                f"- {v.get('view_count', 0):,} views, "
                f"{v.get('like_count', 0):,} likes, "
                f"{v.get('comment_count', 0):,} comments"
            )

    if data["reddit_communities"]:
        sections.append("\n--- REDDIT COMMUNITIES ---")
        for rc in data["reddit_communities"]:
            sections.append(
                f"  r/{rc['subreddit']}: "
                f"{rc.get('subscribers', 'N/A')} subscribers, "
                f"{rc.get('active_users', 'N/A')} active, "
                f"{rc.get('posts_24h', 'N/A')} posts/24h"
            )
            if rc.get("description"):
                sections.append(f"    Description: {rc['description'][:200]}")

    if data["kindle_data"]:
        sections.append("\n--- KINDLE/AUDIBLE BOOKS ---")
        for kb in data["kindle_data"]:
            sections.append(
                f"  #{kb.get('rank_position', '?')} in {kb.get('category_name', 'Unknown')}: "
                f'"{kb["title"]}" by {kb.get("author", "Unknown")} '
                f"({kb.get('star_rating', 'N/A')} stars, "
                f"{kb.get('review_count', 0)} reviews)"
            )

    if data["adaptation_signals"]:
        sections.append("\n--- EXISTING ADAPTATION SIGNALS ---")
        for sig in data["adaptation_signals"]:
            sections.append(
                f"  [{sig['signal_type']}] {sig.get('title', 'N/A')} "
                f"on {sig.get('network_or_platform', 'N/A')}: "
                f"{sig.get('summary', 'No summary')}"
            )

    data_block = "\n".join(sections)

    prompt = (
        "You are a TV development research analyst. Analyze the following "
        "fandom/topic data and produce a comprehensive fandom profile for "
        "TV executives evaluating adaptation potential.\n\n"
        f"{data_block}\n\n"
        "Based on ALL the data above, generate a fandom profile as a JSON object.\n"
        f"{PROFILE_SCHEMA_DESCRIPTION}\n\n"
        "IMPORTANT:\n"
        "- Base your analysis strictly on the data provided. If data is sparse, say so.\n"
        "- Be specific about numbers and trends where available.\n"
        "- The pitch_hook should be vivid and memorable.\n"
        "- Return ONLY the JSON object, no markdown fences, no extra text.\n"
    )
    return prompt


def generate_profile(topic_id):
    logger.info("Generating fandom profile for topic_id=%s", topic_id)

    data = _gather_topic_data(topic_id)
    if data is None:
        logger.error("Topic not found: topic_id=%s", topic_id)
        return None

    prompt = _build_prompt(data)

    client = OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=OPENROUTER_API_KEY,
    )

    try:
        response = client.chat.completions.create(
            model=MODEL,
            max_tokens=4096,
            messages=[{"role": "user", "content": prompt}],
        )
    except APIError as e:
        logger.error("OpenRouter API error for topic_id=%s: %s", topic_id, e)
        return None

    raw_text = response.choices[0].message.content.strip()

    if raw_text.startswith("```"):
        lines = raw_text.split("\n")
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        raw_text = "\n".join(lines)

    try:
        profile = json.loads(raw_text)
    except json.JSONDecodeError as e:
        logger.error(
            "Failed to parse profile JSON for topic_id=%s: %s\nRaw response: %s",
            topic_id,
            e,
            raw_text[:500],
        )
        return None

    execute_write(
        """
        INSERT INTO fandom_profile (topic_id, profile_json, generated_at, model_used, prompt_version)
        VALUES (%s, %s, NOW(), %s, %s)
        ON CONFLICT (topic_id) DO UPDATE SET
            profile_json = EXCLUDED.profile_json,
            generated_at = EXCLUDED.generated_at,
            model_used = EXCLUDED.model_used,
            prompt_version = EXCLUDED.prompt_version
        """,
        (topic_id, json.dumps(profile), MODEL, PROMPT_VERSION),
    )

    logger.info(
        "Profile generated and stored for topic_id=%s (model=%s, prompt=%s)",
        topic_id,
        MODEL,
        PROMPT_VERSION,
    )
    return profile


def auto_profile_top_topics(min_score=60):
    logger.info("Auto-profiling topics with composite_score > %s", min_score)

    topics = execute_query(
        """
        SELECT DISTINCT ts.topic_id, ts.composite_score, t.display_name
        FROM topic_score ts
        JOIN topic t ON t.id = ts.topic_id
        WHERE ts.composite_score > %s
          AND ts.score_date = (
              SELECT MAX(score_date) FROM topic_score
          )
          AND ts.topic_id NOT IN (
              SELECT fp.topic_id FROM fandom_profile fp
              WHERE fp.generated_at > NOW() - INTERVAL '7 days'
          )
        ORDER BY ts.composite_score DESC
        """,
        (min_score,),
    )

    if not topics:
        logger.info("No topics above score %s needing profiles", min_score)
        return []

    logger.info("Found %d topics to profile", len(topics))

    results = []
    for row in topics:
        topic_id = row["topic_id"]
        display_name = row["display_name"]
        score = row["composite_score"]
        logger.info(
            "Profiling topic_id=%s (%s) with score=%.2f",
            topic_id,
            display_name,
            float(score),
        )
        try:
            profile = generate_profile(topic_id)
            if profile:
                results.append(
                    {
                        "topic_id": topic_id,
                        "display_name": display_name,
                        "score": float(score),
                        "profile": profile,
                    }
                )
        except Exception:
            logger.exception(
                "Failed to profile topic_id=%s (%s)", topic_id, display_name
            )

    logger.info("Auto-profiling complete: %d/%d succeeded", len(results), len(topics))
    return results
