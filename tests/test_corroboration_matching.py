from urllib.parse import unquote

from engine import corroboration


class _FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def _reddit_payload(posts):
    return {"data": {"children": [{"data": post} for post in posts]}}


def test_reddit_corroboration_filters_ambiguous_non_book_posts(monkeypatch):
    def fake_get(url, params=None, headers=None, timeout=0):
        del headers, timeout
        assert url == "https://www.reddit.com/search.json"
        query = (params or {}).get("q", "")
        if "The Tenant" in query:
            return _FakeResponse(
                200,
                _reddit_payload(
                    [
                        {
                            "title": "My tenant stopped paying rent, what now?",
                            "selftext": "Landlord in Illinois dealing with eviction",
                            "subreddit": "Landlord",
                            "score": 42,
                        },
                        {
                            "title": "Tenant rights after apartment flood",
                            "selftext": "Need legal advice for lease dispute",
                            "subreddit": "legaladvice",
                            "score": 33,
                        },
                    ]
                ),
            )
        return _FakeResponse(200, _reddit_payload([]))

    monkeypatch.setattr(corroboration.requests, "get", fake_get)

    assert corroboration.corroborate_reddit("The Tenant", "Freida McFadden") is None


def test_reddit_corroboration_keeps_author_supported_book_posts(monkeypatch):
    def fake_get(url, params=None, headers=None, timeout=0):
        del headers, timeout
        assert url == "https://www.reddit.com/search.json"
        query = (params or {}).get("q", "")
        if query == "Fourth Wing Rebecca Yarros":
            return _FakeResponse(
                200,
                _reddit_payload(
                    [
                        {
                            "title": "Finished Fourth Wing by Rebecca Yarros",
                            "selftext": "Booktok got me and now I need Iron Flame",
                            "subreddit": "fantasyromance",
                            "score": 120,
                        },
                        {
                            "title": "Fourth Wing discussion thread",
                            "selftext": "Rebecca Yarros worldbuilding was fun",
                            "subreddit": "books",
                            "score": 87,
                        },
                    ]
                ),
            )
        return _FakeResponse(200, _reddit_payload([]))

    monkeypatch.setattr(corroboration.requests, "get", fake_get)

    payload = corroboration.corroborate_reddit("Fourth Wing", "Rebecca Yarros")

    assert payload is not None
    assert payload["recent_posts"] == 2
    assert payload["matched_query"] == "Fourth Wing Rebecca Yarros"


def test_wikipedia_corroboration_resolves_search_before_pageviews(monkeypatch):
    def fake_get(url, params=None, headers=None, timeout=0):
        del headers, timeout
        if url == "https://en.wikipedia.org/w/api.php":
            return _FakeResponse(
                200,
                {
                    "query": {
                        "search": [
                            {"title": "The Tenant"},
                            {"title": "The Tenant (novel)"},
                        ]
                    }
                },
            )

        decoded_url = unquote(url)
        if "The_Tenant_(novel)/daily/" in decoded_url:
            return _FakeResponse(
                200,
                {
                    "items": [
                        {"views": 1200},
                        {"views": 1500},
                        {"views": 1800},
                    ]
                },
            )

        return _FakeResponse(404, {})

    monkeypatch.setattr(corroboration.requests, "get", fake_get)

    payload = corroboration.corroborate_wikipedia("The Tenant", "Freida McFadden")

    assert payload is not None
    assert payload["matched_title"] == "The Tenant (novel)"


def test_google_trends_corroboration_falls_back_to_bare_title_query(monkeypatch):
    monkeypatch.setattr(corroboration, "SERPAPI_KEY", "test-key")

    def fake_get(url, params=None, headers=None, timeout=0):
        del headers, timeout
        assert url == "https://serpapi.com/search.json"
        query = (params or {}).get("q", "")
        if query == "Fourth Wing Rebecca Yarros":
            return _FakeResponse(
                200,
                {"interest_over_time": {"timeline_data": []}},
            )
        if query == "Fourth Wing":
            return _FakeResponse(
                200,
                {
                    "interest_over_time": {
                        "timeline_data": [
                            {"values": [{"extracted_value": 50}]},
                            {"values": [{"extracted_value": 60}]},
                        ]
                    }
                },
            )
        return _FakeResponse(200, {"interest_over_time": {"timeline_data": []}})

    monkeypatch.setattr(corroboration.requests, "get", fake_get)

    payload = corroboration.corroborate_google_trends("Fourth Wing", "Rebecca Yarros")

    assert payload is not None
    assert payload["matched_query"] == "Fourth Wing"
    assert payload["match_confidence"] == 0.7
    assert payload["ambiguous_match"] is False


def test_google_trends_marks_single_token_bare_title_queries_ambiguous(monkeypatch):
    monkeypatch.setattr(corroboration, "SERPAPI_KEY", "test-key")

    def fake_get(url, params=None, headers=None, timeout=0):
        del headers, timeout
        assert url == "https://serpapi.com/search.json"
        query = (params or {}).get("q", "")
        if query == "It Stephen King":
            return _FakeResponse(
                200,
                {"interest_over_time": {"timeline_data": []}},
            )
        if query == "It":
            return _FakeResponse(
                200,
                {
                    "interest_over_time": {
                        "timeline_data": [
                            {"values": [{"extracted_value": 70}]},
                            {"values": [{"extracted_value": 75}]},
                        ]
                    }
                },
            )
        return _FakeResponse(200, {"interest_over_time": {"timeline_data": []}})

    monkeypatch.setattr(corroboration.requests, "get", fake_get)

    payload = corroboration.corroborate_google_trends("It", "Stephen King")

    assert payload is not None
    assert payload["matched_query"] == "It"
    assert payload["match_confidence"] == 0.5
    assert payload["ambiguous_match"] is True


def test_google_trends_does_not_fallback_to_bare_generic_title_query(monkeypatch):
    monkeypatch.setattr(corroboration, "SERPAPI_KEY", "test-key")
    seen_queries = []

    def fake_get(url, params=None, headers=None, timeout=0):
        del headers, timeout
        assert url == "https://serpapi.com/search.json"
        query = (params or {}).get("q", "")
        seen_queries.append(query)
        if query == "The Tenant Freida McFadden":
            return _FakeResponse(
                200,
                {"interest_over_time": {"timeline_data": []}},
            )
        raise AssertionError(f"unexpected fallback query: {query}")

    monkeypatch.setattr(corroboration.requests, "get", fake_get)

    payload = corroboration.corroborate_google_trends("The Tenant", "Freida McFadden")

    assert payload is None
    assert seen_queries == ["The Tenant Freida McFadden"]


def test_shared_match_signal_exposes_author_ratio_for_follow_up_guards():
    signal = corroboration._shared_match_signal(
        "The Tenant",
        "Freida McFadden",
        "Finished The Tenant by Freida McFadden last night.",
    )

    assert signal["is_match"] is True
    assert signal["author_ratio"] == 1.0


def test_reddit_corroboration_keeps_short_title_book_context_without_author_mention(
    monkeypatch,
):
    def fake_get(url, params=None, headers=None, timeout=0):
        del headers, timeout
        assert url == "https://www.reddit.com/search.json"
        query = (params or {}).get("q", "")
        if query == "Fourth Wing Rebecca Yarros":
            return _FakeResponse(200, _reddit_payload([]))
        if query == "Fourth Wing":
            return _FakeResponse(
                200,
                _reddit_payload(
                    [
                        {
                            "title": "Fourth Wing ending discussion",
                            "selftext": "I just finished this and need theories",
                            "subreddit": "Fantasy",
                            "score": 56,
                        }
                    ]
                ),
            )
        return _FakeResponse(200, _reddit_payload([]))

    monkeypatch.setattr(corroboration.requests, "get", fake_get)

    payload = corroboration.corroborate_reddit("Fourth Wing", "Rebecca Yarros")

    assert payload is not None
    assert payload["recent_posts"] == 1
    assert payload["matched_query"] == "Fourth Wing"


def test_reddit_corroboration_does_not_accept_bookish_subreddit_alone(monkeypatch):
    def fake_get(url, params=None, headers=None, timeout=0):
        del headers, timeout
        assert url == "https://www.reddit.com/search.json"
        query = (params or {}).get("q", "")
        if query == "The Tenant Freida McFadden":
            return _FakeResponse(200, _reddit_payload([]))
        if query == "The Tenant":
            return _FakeResponse(
                200,
                _reddit_payload(
                    [
                        {
                            "title": "The tenant upstairs is loud every night",
                            "selftext": "Need advice handling this in my building.",
                            "subreddit": "books",
                            "score": 24,
                        }
                    ]
                ),
            )
        return _FakeResponse(200, _reddit_payload([]))

    monkeypatch.setattr(corroboration.requests, "get", fake_get)

    payload = corroboration.corroborate_reddit("The Tenant", "Freida McFadden")

    assert payload is None


def test_reddit_corroboration_rejects_generic_title_even_with_bookish_context(
    monkeypatch,
):
    def fake_get(url, params=None, headers=None, timeout=0):
        del headers, timeout
        assert url == "https://www.reddit.com/search.json"
        query = (params or {}).get("q", "")
        if query == "The Tenant Freida McFadden":
            return _FakeResponse(200, _reddit_payload([]))
        if query == "The Tenant":
            return _FakeResponse(
                200,
                _reddit_payload(
                    [
                        {
                            "title": "The Tenant ending discussion",
                            "selftext": "I just finished this book and need theories.",
                            "subreddit": "books",
                            "score": 61,
                        }
                    ]
                ),
            )
        return _FakeResponse(200, _reddit_payload([]))

    monkeypatch.setattr(corroboration.requests, "get", fake_get)

    payload = corroboration.corroborate_reddit("The Tenant", "Freida McFadden")

    assert payload is None


def test_reddit_corroboration_keeps_generic_title_when_author_is_present(monkeypatch):
    def fake_get(url, params=None, headers=None, timeout=0):
        del headers, timeout
        assert url == "https://www.reddit.com/search.json"
        query = (params or {}).get("q", "")
        if query == "The Tenant Freida McFadden":
            return _FakeResponse(
                200,
                _reddit_payload(
                    [
                        {
                            "title": "Finished The Tenant by Freida McFadden",
                            "selftext": "This book ending was wild.",
                            "subreddit": "thrillers",
                            "score": 88,
                        }
                    ]
                ),
            )
        return _FakeResponse(200, _reddit_payload([]))

    monkeypatch.setattr(corroboration.requests, "get", fake_get)

    payload = corroboration.corroborate_reddit("The Tenant", "Freida McFadden")

    assert payload is not None
    assert payload["recent_posts"] == 1
    assert payload["matched_query"] == "The Tenant Freida McFadden"


def test_tiktok_corroboration_keeps_only_validated_posts_and_records_query(monkeypatch):
    monkeypatch.setattr(corroboration, "ENSEMBLEDATA_API_TOKEN", "test-ensemble")

    def fake_fetch_keyword_posts(keyword, period="7"):
        del period
        if keyword == "Fourth Wing Rebecca Yarros":
            return [{"id": "off-1", "desc": "new apartment wing paint tips"}]
        if keyword == "Fourth Wing":
            return [
                {
                    "id": "good-1",
                    "desc": "Fourth Wing book ending theory",
                    "stats": {"playCount": 100, "diggCount": 12},
                    "author": {"uniqueId": "reader1"},
                },
                {
                    "id": "bad-1",
                    "desc": "fourth wing architecture walk-through",
                    "stats": {"playCount": 400, "diggCount": 30},
                    "author": {"uniqueId": "builder1"},
                },
            ]
        return []

    monkeypatch.setattr("sources.tiktok.fetch_keyword_posts", fake_fetch_keyword_posts)
    monkeypatch.setattr(
        "sources.tiktok.aggregate_posts_by_date",
        lambda posts: {},
    )
    monkeypatch.setattr(
        "sources.tiktok.bucket_posts_by_date",
        lambda posts: {},
    )
    monkeypatch.setattr(
        "sources.tiktok.get_top_posts",
        lambda posts, n=3: list(posts)[:n],
    )

    payload = corroboration._corroborate_tiktok("Fourth Wing", "Rebecca Yarros")

    assert payload is not None
    assert payload["recent_posts"] == 1
    assert payload["matched_query"] == "Fourth Wing"


def test_tiktok_corroboration_rejects_generic_title_without_author_support(
    monkeypatch,
):
    monkeypatch.setattr(corroboration, "ENSEMBLEDATA_API_TOKEN", "test-ensemble")

    def fake_fetch_keyword_posts(keyword, period="7"):
        del period
        if keyword == "The Tenant Freida McFadden":
            return []
        if keyword == "The Tenant":
            return [
                {
                    "id": "tenant-1",
                    "desc": "The Tenant novel ending broke me #booktok",
                    "stats": {"playCount": 1200, "diggCount": 140},
                    "author": {"uniqueId": "reader1"},
                }
            ]
        return []

    monkeypatch.setattr("sources.tiktok.fetch_keyword_posts", fake_fetch_keyword_posts)
    monkeypatch.setattr("sources.tiktok.aggregate_posts_by_date", lambda posts: {})
    monkeypatch.setattr("sources.tiktok.bucket_posts_by_date", lambda posts: {})
    monkeypatch.setattr(
        "sources.tiktok.get_top_posts", lambda posts, n=3: list(posts)[:n]
    )

    payload = corroboration._corroborate_tiktok("The Tenant", "Freida McFadden")

    assert payload is None


def test_serpapi_news_corroboration_keeps_author_supported_articles(monkeypatch):
    monkeypatch.setattr(corroboration, "SERPAPI_KEY", "test-key")

    def fake_get(url, params=None, headers=None, timeout=0):
        del headers, timeout
        assert url == "https://serpapi.com/search.json"
        assert (params or {}).get("engine") == "google_news"
        query = (params or {}).get("q", "")
        if query == "Fourth Wing Rebecca Yarros":
            return _FakeResponse(
                200,
                {
                    "news_results": [
                        {
                            "title": "Fourth Wing by Rebecca Yarros keeps dominating bestseller chatter",
                            "snippet": "Readers and retailers are still talking about the fantasy novel.",
                            "source": {"name": "Book Riot"},
                            "date": "2 days ago",
                            "link": "https://example.com/fourth-wing-news-1",
                        },
                        {
                            "title": "How Rebecca Yarros turned Fourth Wing into a crossover phenomenon",
                            "snippet": "The book continues to gain readers outside core romantasy circles.",
                            "source": {"name": "Publishers Weekly"},
                            "date": "1 day ago",
                            "link": "https://example.com/fourth-wing-news-2",
                        },
                    ]
                },
            )
        return _FakeResponse(200, {"news_results": []})

    monkeypatch.setattr(corroboration.requests, "get", fake_get)

    payload = corroboration.corroborate_serpapi_news(
        "Fourth Wing", "Rebecca Yarros"
    )

    assert payload is not None
    assert payload["matched_query"] == "Fourth Wing Rebecca Yarros"
    assert payload["matched_results"] == 2
    assert payload["unique_sources"] == 2
    assert payload["items"][0]["source"] == "Book Riot"


def test_serpapi_organic_corroboration_rejects_generic_title_without_author_support(
    monkeypatch,
):
    monkeypatch.setattr(corroboration, "SERPAPI_KEY", "test-key")

    def fake_get(url, params=None, headers=None, timeout=0):
        del headers, timeout
        assert url == "https://serpapi.com/search.json"
        assert (params or {}).get("engine") == "google"
        query = (params or {}).get("q", "")
        if query == "The Tenant Freida McFadden":
            return _FakeResponse(200, {"organic_results": []})
        if query == "The Tenant":
            return _FakeResponse(
                200,
                {
                    "organic_results": [
                        {
                            "title": "Tenant rights in Illinois",
                            "snippet": "What every renter should know before signing a lease.",
                            "displayed_link": "www.legalhelp.org",
                            "link": "https://www.legalhelp.org/tenant-rights",
                            "position": 1,
                        }
                    ]
                },
            )
        return _FakeResponse(200, {"organic_results": []})

    monkeypatch.setattr(corroboration.requests, "get", fake_get)

    payload = corroboration.corroborate_serpapi_organic(
        "The Tenant", "Freida McFadden"
    )

    assert payload is None


def test_web_intel_includes_query_candidates_in_prompt_and_payload(monkeypatch):
    monkeypatch.setattr(corroboration, "OPENROUTER_API_KEY", "test-openrouter")
    captured = {}

    def fake_call_openrouter(model, max_tokens, messages):
        captured["model"] = model
        captured["max_tokens"] = max_tokens
        captured["messages"] = messages
        return (
            '{"web_mentions":[],"adaptation_status":"none",'
            '"adaptation_details":null,"buzz_summary":"none","signal_strength":"none"}'
        )

    monkeypatch.setattr(corroboration, "_call_openrouter", fake_call_openrouter)

    payload = corroboration.corroborate_web_intel("Fourth Wing", "Rebecca Yarros")

    assert payload is not None
    assert payload["query_candidates"] == [
        "Fourth Wing Rebecca Yarros",
        "Fourth Wing",
    ]
    user_prompt = captured["messages"][1]["content"]
    assert "Fourth Wing Rebecca Yarros" in user_prompt
    assert "Fourth Wing" in user_prompt


def test_summarize_match_signals_uses_best_signal_not_any_ambiguous_flag():
    summary = corroboration._summarize_match_signals(
        [
            {"match_confidence": 0.82, "ambiguous_match": False},
            {"match_confidence": 0.55, "ambiguous_match": True},
        ]
    )

    assert summary == {"match_confidence": 0.82, "ambiguous_match": False}
