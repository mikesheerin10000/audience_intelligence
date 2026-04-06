import json
import logging
import re
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote, urlparse

import requests

from config.settings import (
    ENSEMBLEDATA_API_TOKEN,
    LLM_MODEL,
    OPENROUTER_API_KEY,
    SERPAPI_KEY,
)
from engine.book_match import (
    build_book_query_candidates,
    normalize_match_text,
    strip_title_suffixes,
)
from sources.social_helpers import classify_ensembledata_failure

logger = logging.getLogger(__name__)

MAX_INSTAGRAM_HASHTAGS = 6
MAX_INSTAGRAM_TOP_POSTS = 3
INSTAGRAM_REFRESH_COOLDOWN = timedelta(minutes=15)
MAX_SERPAPI_RESULT_ITEMS = 5
_GENERIC_INSTAGRAM_HASHTAGS = {
    "bookstagram",
    "books",
    "book",
    "booklover",
    "booklovers",
    "bookrecommendations",
    "bookrecommendation",
    "bookrecs",
    "bookcommunity",
    "kindlereads",
    "kindlebooks",
    "romancebooks",
    "readersofinstagram",
}
_INSTAGRAM_HASHTAG_PROMPT = """\
You generate Instagram hashtags for one exact book.

Rules:
- Return JSON only: {"hashtags": ["tag1", "tag2", "tag3"]}
- Provide 3 to 6 hashtags maximum.
- Use only book-specific hashtags tied to the exact title, author, or series.
- Reject broad genre or reading-community hashtags such as bookstagram, books, romancebooks, fantasybooks, kindlereads.
- Do not include the # symbol.
- Prefer precision over recall.
"""

_BOOK_CONTEXT_HINTS = {
    "author",
    "book",
    "books",
    "novel",
    "novella",
    "series",
    "chapter",
    "chapters",
    "read",
    "reading",
    "reread",
    "audiobook",
    "kindle",
    "hardcover",
    "paperback",
    "spoiler",
    "plot",
    "characters",
    "booktok",
    "discussion",
    "review",
    "ending",
    "theory",
    "theories",
    "finished",
}
_TITLE_STOPWORDS = {"a", "an", "the", "of", "and", "to", "in", "on"}
_TITLE_FILLER_TOKENS = {
    "it",
    "its",
    "s",
    "my",
    "your",
    "our",
    "his",
    "her",
    "their",
    "maybe",
}
_GENERIC_TITLE_TOKENS = {
    "blend",
    "fate",
    "rare",
    "tenant",
}
_STRONG_BOOK_DISAMBIGUATORS = {
    "novel",
    "novella",
    "series",
    "paperback",
    "hardcover",
    "audiobook",
}
_DISPLAY_CORROBORATION_META_KEYS = {"ai_digest", "spiking_categories"}
_DISPLAY_SOURCE_NAMES = {
    "google_trends": "Google Trends",
    "serpapi_news": "Google News",
    "serpapi_organic": "Google Search",
    "wikipedia": "Wikipedia",
    "reddit": "Reddit",
    "goodreads": "Goodreads",
    "tiktok": "TikTok",
    "instagram": "Instagram",
    "web_intel": "Web Intelligence",
}


def _mean(values):
    if not values:
        return 0.0
    return sum(values) / len(values)


def _tokenize_normalized(text):
    return [token for token in normalize_match_text(text).split() if token]


def _keyword_in_text(keyword, text):
    return bool(re.search(rf"\b{re.escape(keyword)}\b", text))


def _meaningful_title_tokens(title):
    return [
        token
        for token in _tokenize_normalized(title)
        if token not in _TITLE_STOPWORDS and token not in _TITLE_FILLER_TOKENS
    ]


def _is_generic_title(title):
    tokens = _meaningful_title_tokens(strip_title_suffixes(title) or title)
    return bool(tokens) and all(token in _GENERIC_TITLE_TOKENS for token in tokens)


def _query_includes_author_tokens(query, author):
    author_tokens = _tokenize_normalized(author)
    if not author_tokens:
        return False
    query_tokens = set(_tokenize_normalized(query))
    return all(token in query_tokens for token in author_tokens)


def _should_skip_generic_title_query(title, author, query):
    return _is_generic_title(title) and not _query_includes_author_tokens(query, author)


def _shared_match_signal(title, author, text):
    normalized_text = normalize_match_text(text)
    base_title = strip_title_suffixes(title)
    normalized_title = normalize_match_text(title)
    normalized_base_title = normalize_match_text(base_title)
    title_tokens = [
        token
        for token in _tokenize_normalized(base_title or title)
        if token not in _TITLE_STOPWORDS
    ]
    author_tokens = _tokenize_normalized(author)

    title_exact = bool(
        normalized_title and _keyword_in_text(normalized_title, normalized_text)
    ) or bool(
        normalized_base_title
        and _keyword_in_text(normalized_base_title, normalized_text)
    )
    matched_title_tokens = sum(
        1 for token in title_tokens if _keyword_in_text(token, normalized_text)
    )
    title_ratio = (
        matched_title_tokens / len(title_tokens)
        if title_tokens
        else (1.0 if title else 0.0)
    )

    matched_author_tokens = sum(
        1 for token in author_tokens if _keyword_in_text(token, normalized_text)
    )
    author_ratio = matched_author_tokens / len(author_tokens) if author_tokens else 0.0

    has_book_context = any(
        _keyword_in_text(keyword, normalized_text) for keyword in _BOOK_CONTEXT_HINTS
    )
    has_strong_disambiguator = any(
        _keyword_in_text(keyword, normalized_text)
        for keyword in _STRONG_BOOK_DISAMBIGUATORS
    )
    short_title = len(title_tokens) <= 2
    generic_title = _is_generic_title(base_title or title)
    generic_title_without_disambiguation = (
        generic_title and author_ratio == 0.0 and not has_strong_disambiguator
    )
    ambiguous_match = short_title and not has_book_context and author_ratio == 0.0
    if generic_title_without_disambiguation:
        ambiguous_match = True

    confidence = 0.0
    confidence += 0.6 if title_exact else 0.0
    confidence += min(0.3, title_ratio * 0.3)
    if author_tokens:
        confidence += min(0.2, author_ratio * 0.2)
    confidence += 0.1 if has_book_context else 0.0
    if generic_title_without_disambiguation:
        confidence = min(confidence, 0.59)
    confidence = round(min(1.0, confidence), 3)

    is_match = title_ratio >= 0.8 and (title_exact or has_book_context)
    if author_tokens:
        is_match = is_match and (author_ratio >= 0.5 or has_book_context)
    is_match = is_match and not ambiguous_match

    return {
        "is_match": is_match,
        "match_confidence": confidence,
        "ambiguous_match": ambiguous_match,
        "author_ratio": round(author_ratio, 3),
    }


def _social_match_signal(title, author, text):
    signal = _shared_match_signal(title, author, text)
    if not signal["is_match"]:
        return signal

    if not _is_generic_title(title):
        return signal

    if float(signal.get("author_ratio") or 0.0) >= 0.5:
        return signal

    return {
        "is_match": False,
        "match_confidence": min(signal["match_confidence"], 0.59),
        "ambiguous_match": True,
        "author_ratio": signal.get("author_ratio", 0.0),
    }


def _summarize_match_signals(matches):
    if not matches:
        return {"match_confidence": 0.0, "ambiguous_match": False}

    normalized_matches = []
    for match in matches:
        try:
            confidence = round(float(match.get("match_confidence") or 0.0), 3)
        except (AttributeError, TypeError, ValueError):
            confidence = 0.0
        normalized_matches.append(
            {
                "match_confidence": confidence,
                "ambiguous_match": bool(match.get("ambiguous_match")),
            }
        )

    return max(
        normalized_matches,
        key=lambda match: (
            match["match_confidence"],
            not match["ambiguous_match"],
        ),
    )


def _google_trends_query_metadata(title, author, query):
    # Trends gives us a timeline for the query string, not textual search results.
    # This metadata is therefore query-level specificity, not content validation.
    title_tokens = [
        token
        for token in _tokenize_normalized(strip_title_suffixes(title) or title)
        if token not in _TITLE_STOPWORDS
    ]
    includes_author = _query_includes_author_tokens(query, author)
    if includes_author:
        return {"match_confidence": 1.0, "ambiguous_match": False}

    ambiguous_match = len(title_tokens) <= 1 or _is_generic_title(title)
    return {
        "match_confidence": 0.5 if ambiguous_match else 0.7,
        "ambiguous_match": ambiguous_match,
    }


def _encode_wikipedia_article(title):
    return quote(title.replace(" ", "_"), safe="()_")


def _sanitize_instagram_hashtags(tags):
    cleaned = []
    seen = set()
    for raw in tags or []:
        tag = str(raw or "").strip().lstrip("#").lower()
        if not tag or tag in _GENERIC_INSTAGRAM_HASHTAGS or tag in seen:
            continue
        seen.add(tag)
        cleaned.append(tag)
        if len(cleaned) >= MAX_INSTAGRAM_HASHTAGS:
            break
    return cleaned


def _instagram_utcnow():
    return datetime.now(timezone.utc)


def _is_nonpositive_corroboration_payload(payload):
    if not isinstance(payload, dict):
        return not bool(payload)
    status = str(payload.get("status") or "").strip().lower()
    return status in {"error", "empty", "rate_limited", "unavailable"}


def _visible_corroboration_payload(corroboration, hidden_sources=None):
    if not isinstance(corroboration, dict):
        return {}
    hidden = {str(key) for key in (hidden_sources or [])}
    return {
        key: deepcopy(value)
        for key, value in corroboration.items()
        if key not in _DISPLAY_CORROBORATION_META_KEYS and key not in hidden
    }


def _extract_ai_digest_text(corroboration):
    if isinstance(corroboration, str):
        raw = corroboration.strip()
    elif isinstance(corroboration, dict):
        digest = corroboration.get("ai_digest")
        if isinstance(digest, str):
            raw = digest.strip()
        elif isinstance(digest, dict) and isinstance(digest.get("summary"), str):
            raw = digest["summary"].strip()
        else:
            return None
    else:
        return None

    if not raw:
        return None

    if raw.startswith("{"):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            summary = parsed.get("summary")
            if isinstance(summary, str) and summary.strip():
                return summary.strip()

    return raw


def _digest_mentions_hidden_sources(text, visible_corroboration):
    lowered = text.lower()
    visible_keys = set(visible_corroboration.keys())
    for key, label in _DISPLAY_SOURCE_NAMES.items():
        if key in visible_keys:
            continue
        if label.lower() in lowered:
            return True
    return False


def _corroboration_data_summary(corroboration):
    data_summary = []
    if "google_trends" in corroboration:
        gt = corroboration["google_trends"]
        if not _is_nonpositive_corroboration_payload(gt):
            data_summary.append(
                f"Google Trends is averaging {gt.get('recent_avg', 'N/A')}/100 interest."
            )
    if "wikipedia" in corroboration:
        wikipedia = corroboration["wikipedia"]
        if not _is_nonpositive_corroboration_payload(wikipedia):
            data_summary.append(
                f"Wikipedia is averaging {wikipedia.get('avg_daily_views', 0):.0f} daily views."
            )
    if "reddit" in corroboration:
        reddit = corroboration["reddit"]
        if not _is_nonpositive_corroboration_payload(reddit):
            data_summary.append(
                f"Reddit shows {reddit.get('recent_posts', 0)} posts across "
                f"{reddit.get('unique_subreddits', 0)} subreddits."
            )
    if "goodreads" in corroboration:
        goodreads = corroboration["goodreads"]
        if not _is_nonpositive_corroboration_payload(goodreads):
            total_reviews = int(goodreads.get("total_reviews", 0) or 0)
            total_ratings = int(goodreads.get("total_ratings", 0) or 0)
            avg_rating = goodreads.get("avg_rating")
            if total_reviews > 0 or total_ratings > 0:
                summary = (
                    f"Goodreads shows {total_reviews:,} reviews and {total_ratings:,} ratings."
                )
                if avg_rating:
                    summary = (
                        f"{summary[:-1]} with an average rating of {float(avg_rating):.2f}."
                    )
                data_summary.append(summary)
    if "serpapi_news" in corroboration:
        news = corroboration["serpapi_news"]
        if not _is_nonpositive_corroboration_payload(news):
            data_summary.append(
                f"Google News found {news.get('matched_results', 0)} matched articles across "
                f"{news.get('unique_sources', 0)} outlets."
            )
    if "serpapi_organic" in corroboration:
        organic = corroboration["serpapi_organic"]
        if not _is_nonpositive_corroboration_payload(organic):
            data_summary.append(
                f"Google Search found {organic.get('matched_results', 0)} matched pages across "
                f"{organic.get('unique_domains', 0)} domains."
            )
    if "tiktok" in corroboration:
        tiktok = corroboration["tiktok"]
        if not _is_nonpositive_corroboration_payload(tiktok):
            data_summary.append(
                f"TikTok shows {tiktok.get('recent_posts', 0)} posts, "
                f"{tiktok.get('total_views', 0):,} views, and "
                f"{tiktok.get('unique_creators', 0)} creators."
            )
    if "instagram" in corroboration:
        instagram = corroboration["instagram"]
        if not _is_nonpositive_corroboration_payload(instagram):
            summary = instagram.get("summary") or {}
            data_summary.append(
                f"Instagram shows {summary.get('sample_post_count', 0)} posts and "
                f"{summary.get('total_likes', 0):,} likes."
            )
    if "web_intel" in corroboration:
        web_intel = corroboration["web_intel"]
        if not web_intel.get("parse_failed"):
            if web_intel.get("buzz_summary"):
                data_summary.append(str(web_intel["buzz_summary"]).strip())
            elif (
                web_intel.get("adaptation_status")
                and web_intel["adaptation_status"] != "none"
            ):
                data_summary.append(
                    f"Adaptation status: {web_intel['adaptation_status']}."
                )
    return data_summary


def build_display_ai_digest(title, author, corroboration, hidden_sources=None):
    visible_corroboration = _visible_corroboration_payload(
        corroboration, hidden_sources=hidden_sources
    )
    if not visible_corroboration:
        return None

    digest = _extract_ai_digest_text(corroboration)
    if digest and not _digest_mentions_hidden_sources(digest, visible_corroboration):
        return digest

    summaries = _corroboration_data_summary(visible_corroboration)
    if not summaries:
        return None

    return " ".join(summaries[:2])


def _build_instagram_corroboration_payload(
    generated_hashtags, hashtag_results, refreshed_at
):
    matched_hashtags = []
    all_posts = []
    creators = set()

    for result in hashtag_results or []:
        hashtag = str(result.get("hashtag") or "").strip().lstrip("#").lower()
        posts = result.get("sample_posts") or []
        media_count = int(result.get("media_count") or 0)
        if hashtag:
            matched_hashtags.append(
                {
                    "hashtag": hashtag,
                    "media_count": media_count,
                    "sample_post_count": len(posts),
                }
            )
        for post in posts:
            all_posts.append(dict(post))
            author = str(post.get("author") or "").strip()
            if author:
                creators.add(author)

    all_posts.sort(key=lambda post: int(post.get("likes") or 0), reverse=True)
    total_likes = sum(int(post.get("likes") or 0) for post in all_posts)
    total_comments = sum(int(post.get("comments") or 0) for post in all_posts)

    status = "ready" if matched_hashtags or all_posts else "empty"
    return {
        "status": status,
        "generated_hashtags": list(generated_hashtags or []),
        "matched_hashtags": matched_hashtags,
        "summary": {
            "sample_post_count": len(all_posts),
            "total_likes": total_likes,
            "total_comments": total_comments,
            "unique_creators": len(creators),
        },
        "top_posts": all_posts[:MAX_INSTAGRAM_TOP_POSTS],
        "refreshed_at": refreshed_at,
        "source_api": "ensembledata_instagram_search",
    }


def _extract_json_object(text):
    cleaned = text.strip()
    if "```" in cleaned:
        match = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, re.DOTALL)
        if match:
            cleaned = match.group(1).strip()
    if not cleaned.startswith("{"):
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            cleaned = match.group(0)
    return json.loads(cleaned)


def _parse_instagram_refreshed_at(payload):
    if not isinstance(payload, dict):
        return None
    raw = payload.get("refreshed_at")
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _reuse_recent_instagram_payload(existing_instagram):
    refreshed_at = _parse_instagram_refreshed_at(existing_instagram)
    if refreshed_at is None:
        return None
    age = _instagram_utcnow() - refreshed_at
    if age <= INSTAGRAM_REFRESH_COOLDOWN:
        return deepcopy(existing_instagram)
    return None


def _generate_instagram_hashtags(title, author):
    if not OPENROUTER_API_KEY or not title:
        return []

    user_msg = f"Title: {title}\nAuthor: {author or ''}\n"
    text = _call_openrouter(
        model=LLM_MODEL,
        max_tokens=256,
        messages=[
            {"role": "system", "content": _INSTAGRAM_HASHTAG_PROMPT},
            {"role": "user", "content": user_msg},
        ],
    )
    parsed = _extract_json_object(text)
    return _sanitize_instagram_hashtags(parsed.get("hashtags") or [])


def _fetch_instagram_hashtag_signal(hashtag):
    if not ENSEMBLEDATA_API_TOKEN or not hashtag:
        return None

    from sources.instagram import (
        _extract_hashtag_metrics,
        _sample_posts_from_search,
        fetch_hashtag_recent_posts,
        get_top_posts,
    )

    search_results = fetch_hashtag_recent_posts(hashtag)
    hashtag_meta = _extract_hashtag_metrics(hashtag, search_results) or {}
    sampled_posts = _sample_posts_from_search(search_results, max_users=2, depth=1)
    return {
        "hashtag": hashtag,
        "media_count": int(hashtag_meta.get("media_count") or 0),
        "sample_posts": get_top_posts(sampled_posts, n=MAX_INSTAGRAM_TOP_POSTS),
    }


def _fetch_instagram_keyword_signal(title, author=None):
    if not ENSEMBLEDATA_API_TOKEN:
        return None

    from sources.instagram import (
        _sample_posts_from_search,
        fetch_keyword_posts,
        get_top_posts,
    )

    for query in build_book_query_candidates(title, author):
        search_results = fetch_keyword_posts(query)
        if not search_results:
            continue
        sampled_posts = _sample_posts_from_search(search_results, max_users=2, depth=1)
        if not sampled_posts:
            continue
        top_posts = get_top_posts(sampled_posts, n=20)
        matched_posts = []
        matched_signals = []
        for post in top_posts:
            text = f"{post.get('caption') or ''} {post.get('author') or ''}"
            signal = _social_match_signal(title, author, text)
            if signal["is_match"]:
                matched_posts.append(dict(post))
                matched_signals.append(signal)
        if not matched_posts:
            continue
        summary = _summarize_match_signals(matched_signals)
        return {
            "matched_query": query,
            "match_confidence": summary["match_confidence"],
            "ambiguous_match": summary["ambiguous_match"],
            "results": [
                {
                    "hashtag": "keyword_search",
                    "media_count": len(search_results),
                    "sample_posts": matched_posts[:MAX_INSTAGRAM_TOP_POSTS],
                }
            ],
        }
    return None


def _filter_instagram_signal_posts(signal, title, author=None):
    if not signal:
        return None, []

    posts = signal.get("sample_posts") or []
    filtered_posts = []
    signals = []
    for post in posts:
        text = f"{post.get('caption') or ''} {post.get('author') or ''}"
        match = _social_match_signal(title, author, text)
        if match["is_match"]:
            filtered_posts.append(dict(post))
            signals.append(match)
    if not filtered_posts:
        return None, []

    return {
        "hashtag": signal.get("hashtag"),
        "media_count": int(signal.get("media_count") or 0),
        "sample_posts": filtered_posts,
    }, signals


def _corroborate_instagram(title, author):
    refreshed_at = _instagram_utcnow().isoformat()
    if not ENSEMBLEDATA_API_TOKEN:
        payload = _build_instagram_corroboration_payload([], [], refreshed_at)
        payload["status"] = "unavailable"
        return payload

    try:
        hashtags = (
            _generate_instagram_hashtags(title, author) if OPENROUTER_API_KEY else []
        )
        results = []
        hashtag_signals = []
        for hashtag in hashtags:
            signal = _fetch_instagram_hashtag_signal(hashtag)
            filtered_signal, signals = _filter_instagram_signal_posts(
                signal, title, author
            )
            if filtered_signal:
                results.append(filtered_signal)
                hashtag_signals.extend(signals)
        payload = _build_instagram_corroboration_payload(
            hashtags, results, refreshed_at
        )
        if payload["summary"]["sample_post_count"] > 0:
            summary = _summarize_match_signals(hashtag_signals)
            payload["match_confidence"] = summary["match_confidence"]
            payload["ambiguous_match"] = summary["ambiguous_match"]
            return payload

        keyword_signal = _fetch_instagram_keyword_signal(title, author)
        if keyword_signal:
            payload = _build_instagram_corroboration_payload(
                [],
                keyword_signal["results"],
                refreshed_at,
            )
            payload["matched_query"] = keyword_signal["matched_query"]
            payload["match_confidence"] = keyword_signal["match_confidence"]
            payload["ambiguous_match"] = keyword_signal["ambiguous_match"]
        return payload
    except Exception as e:
        status = classify_ensembledata_failure(e)
        logger.warning(
            "Instagram corroboration failed for %s (%s): %s", title, status, e
        )
        payload = _build_instagram_corroboration_payload([], [], refreshed_at)
        payload["status"] = status
        payload["error"] = (
            "provider_rate_limited"
            if status == "rate_limited"
            else "instagram_corroboration_failed"
        )
        return payload


def corroborate_instagram_for_book(
    asin, title, author, force=False, existing_instagram=None
):
    del asin
    if not force:
        reusable = _reuse_recent_instagram_payload(existing_instagram)
        if reusable is not None:
            return reusable
    return _corroborate_instagram(title, author)


def corroborate_google_trends(title, author=None):
    if not SERPAPI_KEY:
        return None
    try:
        for query in build_book_query_candidates(title, author):
            if _should_skip_generic_title_query(title, author, query):
                continue
            query_metadata = _google_trends_query_metadata(title, author, query)
            resp = requests.get(
                "https://serpapi.com/search.json",
                params={
                    "engine": "google_trends",
                    "q": query,
                    "api_key": SERPAPI_KEY,
                },
                timeout=15,
            )
            if resp.status_code != 200:
                continue
            data = resp.json()
            interest = data.get("interest_over_time", {})
            timeline = interest.get("timeline_data", [])
            if not timeline:
                continue
            recent_values = [
                t["values"][0]["extracted_value"]
                for t in timeline[-4:]
                if t.get("values")
            ]
            if recent_values:
                return {
                    "recent_avg": _mean(recent_values),
                    "data_points": len(timeline),
                    "matched_query": query,
                    "match_confidence": query_metadata["match_confidence"],
                    "ambiguous_match": query_metadata["ambiguous_match"],
                }
    except Exception as e:
        logger.warning("Google Trends corroboration failed for %s: %s", title, e)
    return None


def _normalize_serpapi_source_name(value):
    if isinstance(value, dict):
        value = value.get("name") or value.get("source")
    return str(value or "").strip()


def _normalize_serpapi_domain(value):
    text = str(value or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = f"https://{text.lstrip('/')}"
    parsed = urlparse(text)
    return parsed.netloc.casefold()


def _build_serpapi_items_payload(
    title,
    author,
    query,
    raw_items,
    *,
    item_type,
):
    items = []
    match_signals = []
    unique_sources = set()

    for raw in raw_items or []:
        if not isinstance(raw, dict):
            continue

        item_title = str(raw.get("title") or "").strip()
        snippet = str(raw.get("snippet") or "").strip()
        link = str(raw.get("link") or "").strip()

        if item_type == "news":
            source_name = _normalize_serpapi_source_name(raw.get("source"))
            result_text = " ".join(
                part for part in (item_title, snippet, source_name) if part
            )
            signal = _shared_match_signal(title, author, result_text)
            if not signal["is_match"]:
                continue

            if source_name:
                unique_sources.add(source_name.casefold())
            items.append(
                {
                    "title": item_title,
                    "source": source_name,
                    "date": str(raw.get("date") or "").strip() or None,
                    "snippet": snippet or None,
                    "link": link or None,
                }
            )
        else:
            displayed_link = str(raw.get("displayed_link") or "").strip()
            domain = _normalize_serpapi_domain(displayed_link or link)
            result_text = " ".join(
                part for part in (item_title, snippet, displayed_link, domain) if part
            )
            signal = _shared_match_signal(title, author, result_text)
            if not signal["is_match"]:
                continue

            if domain:
                unique_sources.add(domain)
            items.append(
                {
                    "title": item_title,
                    "domain": domain or None,
                    "snippet": snippet or None,
                    "link": link or None,
                    "position": int(raw.get("position") or 0) or None,
                }
            )

        match_signals.append(signal)

    if not items:
        return None

    summary = _summarize_match_signals(match_signals)
    payload = {
        "matched_query": query,
        "matched_results": len(items),
        "items": items[:MAX_SERPAPI_RESULT_ITEMS],
        "match_confidence": summary["match_confidence"],
        "ambiguous_match": summary["ambiguous_match"],
    }
    if item_type == "news":
        payload["unique_sources"] = len(unique_sources)
        payload["source_api"] = "serpapi_google_news"
    else:
        payload["unique_domains"] = len(unique_sources)
        positions = [
            item["position"]
            for item in items
            if isinstance(item.get("position"), int) and item["position"] > 0
        ]
        payload["best_position"] = min(positions) if positions else None
        payload["source_api"] = "serpapi_google_search"
    return payload


def corroborate_serpapi_news(title, author=None):
    if not SERPAPI_KEY:
        return None
    try:
        for query in build_book_query_candidates(title, author):
            if _should_skip_generic_title_query(title, author, query):
                continue
            resp = requests.get(
                "https://serpapi.com/search.json",
                params={
                    "engine": "google_news",
                    "q": query,
                    "api_key": SERPAPI_KEY,
                },
                timeout=15,
            )
            if resp.status_code != 200:
                continue
            payload = _build_serpapi_items_payload(
                title,
                author,
                query,
                resp.json().get("news_results", []),
                item_type="news",
            )
            if payload:
                return payload
    except Exception as e:
        logger.warning("SerpAPI news corroboration failed for %s: %s", title, e)
    return None


def corroborate_serpapi_organic(title, author=None):
    if not SERPAPI_KEY:
        return None
    try:
        for query in build_book_query_candidates(title, author):
            if _should_skip_generic_title_query(title, author, query):
                continue
            resp = requests.get(
                "https://serpapi.com/search.json",
                params={
                    "engine": "google",
                    "q": query,
                    "api_key": SERPAPI_KEY,
                },
                timeout=15,
            )
            if resp.status_code != 200:
                continue
            payload = _build_serpapi_items_payload(
                title,
                author,
                query,
                resp.json().get("organic_results", []),
                item_type="organic",
            )
            if payload:
                return payload
    except Exception as e:
        logger.warning("SerpAPI organic corroboration failed for %s: %s", title, e)
    return None


def corroborate_wikipedia(title, author=None):
    try:
        matched_page = None
        matched_query = None
        matched_signal = None

        for query in build_book_query_candidates(title, author):
            search_resp = requests.get(
                "https://en.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "list": "search",
                    "format": "json",
                    "srlimit": 5,
                    "srsearch": query,
                },
                headers={"User-Agent": "audience-intelligence/1.0"},
                timeout=10,
            )
            if search_resp.status_code != 200:
                continue
            search_results = search_resp.json().get("query", {}).get("search", [])
            best_for_query = None
            for item in search_results:
                result_title = str(item.get("title") or "")
                result_snippet = str(item.get("snippet") or "")
                signal = _shared_match_signal(
                    title, author, f"{result_title} {result_snippet}"
                )
                if not signal["is_match"]:
                    continue
                if (
                    best_for_query is None
                    or signal["match_confidence"]
                    > best_for_query["signal"]["match_confidence"]
                ):
                    best_for_query = {"title": result_title, "signal": signal}

            if best_for_query is not None:
                matched_page = best_for_query["title"]
                matched_query = query
                matched_signal = best_for_query["signal"]
                break

        if not matched_page:
            return None

        today = date.today()
        start = (today - timedelta(days=30)).strftime("%Y%m%d00")
        end = today.strftime("%Y%m%d00")
        article = _encode_wikipedia_article(matched_page)
        resp = requests.get(
            f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
            f"en.wikipedia/all-access/all-agents/{article}/daily/{start}/{end}",
            headers={"User-Agent": "audience-intelligence/1.0"},
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            items = data.get("items", [])
            if items:
                views = [i["views"] for i in items]
                return {
                    "avg_daily_views": round(_mean(views), 1),
                    "total_views": sum(views),
                    "data_points": len(views),
                    "matched_title": matched_page,
                    "matched_query": matched_query,
                    "match_confidence": matched_signal["match_confidence"],
                    "ambiguous_match": matched_signal["ambiguous_match"],
                }
    except Exception as e:
        logger.warning("Wikipedia corroboration failed for %s: %s", title, e)
    return None


def corroborate_reddit(title, author=None):
    try:
        for query in build_book_query_candidates(title, author):
            resp = requests.get(
                "https://www.reddit.com/search.json",
                params={"q": query, "sort": "new", "limit": 25, "t": "month"},
                headers={"User-Agent": "audience-intelligence:v1.0"},
                timeout=10,
            )
            if resp.status_code != 200:
                continue
            data = resp.json()
            posts = data.get("data", {}).get("children", [])
            if not posts:
                continue

            matched_posts = []
            for post in posts:
                payload = post.get("data", {})
                text = f"{payload.get('title') or ''} {payload.get('selftext') or ''}"
                signal = _social_match_signal(title, author, text)
                if signal["is_match"]:
                    matched_posts.append((payload, signal))

            if not matched_posts:
                continue

            subreddits = set()
            total_score = 0
            signal_summary = _summarize_match_signals(
                [signal for _, signal in matched_posts]
            )
            for payload, _signal in matched_posts:
                subreddits.add(payload.get("subreddit", ""))
                total_score += payload.get("score", 0)

            return {
                "recent_posts": len(matched_posts),
                "unique_subreddits": len(subreddits),
                "total_score": total_score,
                "subreddits": list(subreddits)[:10],
                "matched_query": query,
                "match_confidence": signal_summary["match_confidence"],
                "ambiguous_match": signal_summary["ambiguous_match"],
            }
    except Exception as e:
        logger.warning("Reddit corroboration failed for %s: %s", title, e)
    return None


def _corroborate_tiktok(title, author=None):
    if not ENSEMBLEDATA_API_TOKEN:
        return None
    try:
        from sources.tiktok import (
            aggregate_posts_by_date,
            bucket_posts_by_date,
            fetch_keyword_posts,
            get_top_posts,
        )

        for query in build_book_query_candidates(title, author):
            posts = fetch_keyword_posts(query, period="7")
            if not posts:
                continue

            matched_posts = []
            match_signals = []
            for post in posts:
                text = (
                    f"{post.get('desc') or ''} "
                    f"{post.get('description') or ''} "
                    f"{post.get('author', {}).get('nickname') or ''}"
                )
                signal = _social_match_signal(title, author, text)
                if signal["is_match"]:
                    matched_posts.append(post)
                    match_signals.append(signal)
            if not matched_posts:
                continue

            creators = set()
            total_views = 0
            total_likes = 0
            for p in matched_posts:
                stats = p.get("stats") or {}
                total_views += int(
                    stats.get("playCount") or stats.get("play_count") or 0
                )
                total_likes += int(
                    stats.get("diggCount") or stats.get("digg_count") or 0
                )
                a = p.get("author") or {}
                aid = a.get("uniqueId") or a.get("unique_id") or ""
                if aid:
                    creators.add(aid)

            daily = aggregate_posts_by_date(matched_posts)
            posts_by_date = bucket_posts_by_date(matched_posts)

            today = datetime.now(timezone.utc).date()
            daily_breakdown = []
            for i in range(7):
                dt = today - timedelta(days=6 - i)
                v = daily.get(dt)
                day_top = [
                    p
                    for p in get_top_posts(posts_by_date.get(dt, []), n=3)
                    if p.get("id") and p.get("author")
                ]
                daily_breakdown.append(
                    {
                        "date": str(dt),
                        "post_count": v["post_count"] if v else 0,
                        "total_views": v["total_views"] if v else 0,
                        "top_posts": day_top,
                    }
                )

            top_posts = [
                p
                for p in get_top_posts(matched_posts, n=3)
                if p.get("id") and p.get("author")
            ]

            return {
                "recent_posts": len(matched_posts),
                "total_views": total_views,
                "total_likes": total_likes,
                "unique_creators": len(creators),
                "top_posts": top_posts,
                "daily_breakdown": daily_breakdown,
                "matched_query": query,
                **_summarize_match_signals(match_signals),
            }
    except Exception as e:
        status = classify_ensembledata_failure(e)
        logger.warning("TikTok corroboration failed for %s (%s): %s", title, status, e)
        return {
            "status": status,
            "error": (
                "provider_rate_limited"
                if status == "rate_limited"
                else "tiktok_corroboration_failed"
            ),
            "source_api": "ensembledata_tiktok_keyword_search",
        }
    return None


_WEB_INTEL_PROMPT = """\
You are an entertainment industry research assistant. Given a book/IP title, \
search the web for signs of growing cultural momentum -- viral moments, \
fan community activity, niche fandom activity, underground or highly dedicated \
reader communities, media coverage, bestseller list appearances, and \
audience buzz. The goal is to find EARLY signals of rising interest, before \
any adaptation deal is public, including cases where a title may not be \
mainstream yet but has an unusually committed core fandom.

Rules:
- Search for recent news articles, social media buzz, fan discussions, \
niche community activity, bestseller coverage, and trade press mentions \
about this title.
- Focus on organic audience growth, viral trends, concentrated fandom energy, \
and cultural conversation.
- Return JSON only with this exact structure:
{
  "web_mentions": [
    {"title": "article/post title", "source": "publication name", "date": "YYYY-MM-DD or approximate", "url": "if available", "summary": "one sentence"}
  ],
  "adaptation_status": "none|rumored|announced|in_production|released",
  "adaptation_details": "brief description if any adaptation activity found, or null",
  "buzz_summary": "2-3 sentence summary of the overall cultural conversation around this title right now",
  "signal_strength": "none|weak|moderate|strong"
}
- signal_strength should reflect organic cultural momentum, NOT adaptation \
deal status. A book with no deal but massive fan buzz or a highly active niche \
fandom can be "strong". A book with an announced deal but no organic \
conversation is "weak".
- adaptation_status is informational context only -- report it if found, \
but do not let it inflate signal_strength.
- In buzz_summary, note whether the signal appears broad, niche-but-intense, \
or mostly announcement-driven/noise.
- Treat a small but unusually dedicated fandom as meaningful only when there \
is evidence of repeat discussion, theorizing, recommendation loops, quote \
sharing, fan art, casting chatter, or other signs of evangelism. Do not \
overstate isolated pockets of chatter.
- If you find nothing notable, return empty web_mentions and signal_strength "none".
- Be factual. Do not fabricate articles or URLs.
"""


def corroborate_web_intel(title, author=None):
    if not OPENROUTER_API_KEY:
        return None
    query_candidates = build_book_query_candidates(title, author)
    user_prompt = (
        f"Research this title: {title}" + (f" by {author}" if author else "") + "\n\n"
        "Search query candidates (try these explicitly):\n"
        + "\n".join(f"- {query}" for query in query_candidates)
    )
    try:
        text = _call_openrouter(
            model="perplexity/sonar-pro",
            max_tokens=1024,
            messages=[
                {"role": "system", "content": _WEB_INTEL_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
        )

        try:
            parsed = _extract_json_object(text)
        except (json.JSONDecodeError, ValueError):
            parsed = {
                "web_mentions": [],
                "buzz_summary": text[:500],
                "signal_strength": "none",
                "parse_failed": True,
            }

        parsed["source_model"] = "perplexity/sonar-pro"
        parsed["query_candidates"] = query_candidates
        return parsed
    except Exception as e:
        logger.warning("Web intel corroboration failed for %s: %s", title, e)
    return None


def _call_openrouter(model, max_tokens, messages):
    from openai import OpenAI

    client = OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=OPENROUTER_API_KEY,
    )
    response = client.chat.completions.create(
        model=model,
        max_tokens=max_tokens,
        messages=messages,
    )
    return response.choices[0].message.content.strip()


def _generate_ai_digest(title, author, corroboration):
    if not OPENROUTER_API_KEY or not corroboration:
        return None
    try:
        from openai import OpenAI

        client = OpenAI(
            base_url="https://openrouter.ai/api/v1",
            api_key=OPENROUTER_API_KEY,
        )

        data_summary = _corroboration_data_summary(corroboration)

        if not data_summary:
            return None

        book_label = f"{title} by {author}" if author else title
        prompt = (
            f"You are a TV development analyst. A spike was detected for "
            f'"{book_label}". Here is the cross-platform corroboration data:\n\n'
            + "\n".join(f"- {s}" for s in data_summary)
            + "\n\nWrite a 2-3 sentence executive briefing for a TV producer. "
            "Focus on: what's driving the spike, how broad or concentrated the "
            "signal is, whether this looks like a genuine cultural moment or "
            "noise, and whether there is evidence of a niche but highly "
            "committed fandom that could be strategically hyperserved by an "
            "adaptation. Distinguish between broad mainstream breakout, "
            "niche-but-potent fandom energy, and low-signal noise. Be direct "
            "and specific. No hedging."
        )

        response = client.chat.completions.create(
            model=LLM_MODEL,
            max_tokens=300,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.warning("AI digest generation failed for %s: %s", title, e)
    return None


def _build_spike_corroboration_tasks(asin, title, author, include_instagram):
    tasks = {
        "google_trends": lambda: corroborate_google_trends(title, author),
        "serpapi_news": lambda: corroborate_serpapi_news(title, author),
        "serpapi_organic": lambda: corroborate_serpapi_organic(title, author),
        "wikipedia": lambda: corroborate_wikipedia(title, author),
        "reddit": lambda: corroborate_reddit(title, author),
        "tiktok": lambda: _corroborate_tiktok(title, author),
        "web_intel": lambda: corroborate_web_intel(title, author),
    }
    if include_instagram:
        tasks["instagram"] = lambda: corroborate_instagram_for_book(asin, title, author)
    return tasks


def corroborate_spike(asin, title, author, include_instagram=False):
    from concurrent.futures import ThreadPoolExecutor, as_completed

    results = {}
    tasks = _build_spike_corroboration_tasks(
        asin,
        title,
        author,
        include_instagram=include_instagram,
    )

    with ThreadPoolExecutor(max_workers=len(tasks)) as executor:
        futures = {executor.submit(fn): key for key, fn in tasks.items()}
        for future in as_completed(futures):
            key = futures[future]
            try:
                result = future.result()
                if key == "instagram" and isinstance(result, dict):
                    if result.get("status") == "error":
                        continue
                if result:
                    results[key] = result
            except Exception as e:
                logger.warning("Corroboration %s failed: %s", key, e)

    if results:
        try:
            digest = _generate_ai_digest(title, author, results)
            if digest:
                results["ai_digest"] = {"summary": digest}
        except Exception as e:
            logger.warning("AI digest generation failed: %s", e)

    return results
