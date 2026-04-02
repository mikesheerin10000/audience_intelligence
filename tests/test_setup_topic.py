import logging

from scripts import setup_topic


def test_setup_topic_runs_investigate_after_resolve(monkeypatch):
    calls = []

    def fake_resolve(topic_id, skip_validation=False):
        calls.append(("resolve", topic_id, skip_validation))
        return {"goodreads": {"book_id": "123"}}

    def fake_investigate(topic_id, skip_sources=None):
        calls.append(("investigate", topic_id))
        return {"Goodreads": {"status": "ok"}}

    monkeypatch.setattr(setup_topic.resolve_sources, "resolve", fake_resolve)
    monkeypatch.setattr(
        setup_topic.investigate_mod, "get_source_config", lambda _topic_id: {}
    )
    monkeypatch.setattr(setup_topic.investigate_mod, "investigate", fake_investigate)

    result = setup_topic.setup_topic(42)

    assert calls == [("resolve", 42, False), ("investigate", 42)]
    assert result["resolved"] is True
    assert result["investigated"] is True
    assert result["source_config_keys"] == ["goodreads"]


def test_setup_topic_uses_existing_config_when_resolve_returns_none(monkeypatch):
    investigate_calls = []

    monkeypatch.setattr(
        setup_topic.resolve_sources,
        "resolve",
        lambda topic_id, skip_validation=False: None,
    )
    monkeypatch.setattr(
        setup_topic.investigate_mod,
        "get_source_config",
        lambda _topic_id: {"goodreads": {"book_id": "123"}},
    )
    monkeypatch.setattr(
        setup_topic.investigate_mod,
        "investigate",
        lambda topic_id, skip_sources=None: (
            investigate_calls.append(topic_id) or {"Goodreads": True}
        ),
    )

    result = setup_topic.setup_topic(9)

    assert investigate_calls == [9]
    assert result["resolved"] is False
    assert result["investigated"] is True
    assert result["source_config_keys"] == ["goodreads"]


def test_setup_topic_skips_investigate_when_resolution_left_no_config(
    monkeypatch, caplog
):
    investigate_calls = []
    caplog.set_level(logging.INFO)

    monkeypatch.setattr(
        setup_topic.resolve_sources,
        "resolve",
        lambda topic_id, skip_validation=False: None,
    )
    monkeypatch.setattr(
        setup_topic.investigate_mod, "get_source_config", lambda _topic_id: {}
    )
    monkeypatch.setattr(
        setup_topic.investigate_mod,
        "investigate",
        lambda topic_id, skip_sources=None: investigate_calls.append(topic_id),
    )

    result = setup_topic.setup_topic(10)

    assert investigate_calls == []
    assert result == {
        "resolved": False,
        "investigated": False,
        "reason": "missing_source_config",
        "source_config_keys": [],
    }
    assert "no usable source_config" in caplog.text


def test_setup_topic_logs_and_returns_explicit_failure_when_resolve_errors(
    monkeypatch, caplog
):
    investigate_calls = []
    caplog.set_level(logging.ERROR)

    def fake_resolve(topic_id, skip_validation=False):
        raise RuntimeError("resolver unavailable")

    monkeypatch.setattr(setup_topic.resolve_sources, "resolve", fake_resolve)
    monkeypatch.setattr(
        setup_topic.investigate_mod,
        "investigate",
        lambda topic_id, skip_sources=None: investigate_calls.append(topic_id),
    )

    result = setup_topic.setup_topic(11)

    assert investigate_calls == []
    assert result == {
        "resolved": False,
        "investigated": False,
        "reason": "resolve_failed",
        "source_config_keys": [],
    }
    assert "resolver unavailable" in caplog.text
