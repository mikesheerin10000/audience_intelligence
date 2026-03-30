from sources.tiktok import filter_relevant_posts


def test_filter_relevant_posts_uses_author_context_for_generic_titles():
    posts = [
        {
            "id": "good-1",
            "desc": "Rare Blend by Michelle Naomi Mosley is in KU now.",
            "author": {"uniqueId": "reader1", "nickname": "reader1"},
        },
        {
            "id": "bad-1",
            "desc": "She is a rare blend of beauty, confidence, and calm.",
            "author": {"uniqueId": "wingetfan", "nickname": "wingetfan"},
        },
    ]

    assert filter_relevant_posts(posts, "Rare Blend", "Michelle Naomi Mosley") == [
        posts[0]
    ]


def test_filter_relevant_posts_does_not_fallback_to_all_posts_when_none_match():
    posts = [
        {
            "id": "bad-1",
            "desc": "She is a rare blend of beauty, confidence, and calm.",
            "author": {"uniqueId": "wingetfan", "nickname": "wingetfan"},
        }
    ]

    assert filter_relevant_posts(posts, "Rare Blend", "Michelle Naomi Mosley") == []


def test_filter_relevant_posts_logs_when_strict_matcher_fails(monkeypatch):
    import engine.corroboration as corroboration
    import sources.tiktok as tiktok_source

    posts = [
        {
            "id": "good-1",
            "desc": "Fourth Wing book ending theory",
            "author": {"uniqueId": "reader1", "nickname": "reader1"},
        }
    ]
    warnings = []

    def raise_matcher(*_args, **_kwargs):
        raise RuntimeError("boom")

    def fake_warning(message, *args, **kwargs):
        warnings.append((message, args, kwargs))

    monkeypatch.setattr(corroboration, "_social_match_signal", raise_matcher)
    monkeypatch.setattr(tiktok_source.logger, "warning", fake_warning)

    assert filter_relevant_posts(posts, "Fourth Wing", "Rebecca Yarros") == posts
    assert warnings
