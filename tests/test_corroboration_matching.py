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
