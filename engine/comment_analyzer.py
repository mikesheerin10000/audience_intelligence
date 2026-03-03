import json
import logging
import re

from db.connection import execute_write

logger = logging.getLogger(__name__)

ADAPTATION_KEYWORDS = [
    "movie",
    "tv show",
    "tv series",
    "netflix",
    "series",
    "cast",
    "adaptation",
    "who would play",
    "hbo",
    "hulu",
    "amazon prime",
    "disney",
    "streaming",
    "film",
    "casting",
    "screen",
    "episode",
    "season",
    "premiere",
    "trailer",
]

_KEYWORD_PATTERN = re.compile(
    "|".join(re.escape(kw) for kw in ADAPTATION_KEYWORDS),
    re.IGNORECASE,
)


def analyze_comments(comments: list[dict]) -> dict:
    if not comments:
        return {
            "adaptation_buzz_score": 0.0,
            "top_keywords": [],
            "sample_comments": [],
            "total_comments_analyzed": 0,
        }

    keyword_counts: dict[str, int] = {}
    matching_texts: list[str] = []
    total = 0

    for c in comments:
        text = c.get("text") or c.get("comment") or ""
        if not text.strip():
            continue
        total += 1
        matches = _KEYWORD_PATTERN.findall(text)
        if matches:
            matching_texts.append(text[:300])
            for m in matches:
                kw = m.lower()
                keyword_counts[kw] = keyword_counts.get(kw, 0) + 1

    buzz_score = round(len(matching_texts) / total * 100, 1) if total > 0 else 0.0
    top_keywords = sorted(keyword_counts, key=keyword_counts.get, reverse=True)[:10]
    sample_comments = matching_texts[:5]

    return {
        "adaptation_buzz_score": buzz_score,
        "top_keywords": top_keywords,
        "sample_comments": sample_comments,
        "total_comments_analyzed": total,
    }


def save_comment_signal(post_id: int, analysis: dict):
    execute_write(
        """
        INSERT INTO tiktok_comment_signal
            (post_id, adaptation_buzz_score, top_keywords, sample_comments,
             total_comments_analyzed, analyzed_at)
        VALUES (%s, %s, %s, %s::jsonb, %s, NOW())
        ON CONFLICT (post_id) DO UPDATE SET
            adaptation_buzz_score = EXCLUDED.adaptation_buzz_score,
            top_keywords          = EXCLUDED.top_keywords,
            sample_comments       = EXCLUDED.sample_comments,
            total_comments_analyzed = EXCLUDED.total_comments_analyzed,
            analyzed_at           = NOW()
        """,
        (
            post_id,
            analysis["adaptation_buzz_score"],
            analysis["top_keywords"],
            json.dumps(analysis["sample_comments"]),
            analysis["total_comments_analyzed"],
        ),
    )
