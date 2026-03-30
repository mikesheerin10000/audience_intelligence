import pytest
from fastapi import HTTPException

import engine.promoter as promoter_mod
from api.routes import alerts


def _normalize_sql(sql: str) -> str:
    return " ".join(sql.split())


def _patch_promote_deps(
    monkeypatch,
    fake_query,
    fake_transaction,
    fake_create_topic,
    fake_write=None,
    fake_backfill=None,
):
    monkeypatch.setattr(alerts, "_safe_query", fake_query)
    monkeypatch.setattr(alerts, "_safe_transaction", fake_transaction)
    monkeypatch.setattr(alerts, "_safe_write", fake_write or (lambda *a, **kw: None))
    monkeypatch.setattr(alerts, "_build_book_summary", lambda asin: None)
    monkeypatch.setattr(promoter_mod, "execute_query", fake_query)
    monkeypatch.setattr("engine.topic_resolver.create_topic", fake_create_topic)
    if fake_backfill is not None:
        monkeypatch.setattr(promoter_mod, "backfill_tiktok_signals", fake_backfill)
        monkeypatch.setattr(alerts, "backfill_tiktok_signals", fake_backfill)


def test_promote_kindle_alert_uses_single_transaction(monkeypatch):
    captured_transactions: list[list[tuple[str, list | None]]] = []
    captured_single_writes: list[tuple[str, list | None]] = []

    alert_row = {
        "id": 10,
        "source": "kindle",
        "source_ref": {"asin": "B000TEST"},
        "subject_title": "Test Book",
        "subject_type": "book",
    }

    def fake_query(sql, params=None):
        norm = _normalize_sql(sql)
        if "discovery_alert WHERE id" in norm:
            return [alert_row]
        if "source_config FROM topic" in norm:
            return [{"source_config": None}]
        return []

    def fake_transaction(writes):
        captured_transactions.append(
            [(_normalize_sql(sql), params) for sql, params in writes]
        )

    def fake_write(sql, params=None):
        captured_single_writes.append((_normalize_sql(sql), params))

    _patch_promote_deps(
        monkeypatch,
        fake_query,
        fake_transaction,
        lambda title, category=None: 42,
        fake_write,
    )

    result = alerts.promote_alert(10, alerts.PromoteRequest(auto_setup=False))

    assert result["topic_id"] == 42
    assert len(captured_transactions) == 1
    assert len(captured_single_writes) == 0

    writes = captured_transactions[0]
    sqls = [sql for sql, _ in writes]

    assert any("source_config" in s for s in sqls)
    assert any("topic_watchlist" in s for s in sqls)
    assert any("status = 'promoted'" in s for s in sqls)


def test_promote_kindle_alert_seeds_reddit_config_inside_transaction(monkeypatch):
    captured_transactions: list[list[tuple[str, list | None]]] = []

    alert_row = {
        "id": 10,
        "source": "kindle",
        "source_ref": {"asin": "B000TEST"},
        "subject_title": "Fourth Wing",
        "subject_author": "Rebecca Yarros",
        "subject_type": "book",
        "corroboration": {
            "reddit": {
                "recent_posts": 12,
                "subreddits": ["Fantasy", "suggestmeabook", "u_noiseprofile"],
            }
        },
    }

    def fake_query(sql, params=None):
        norm = _normalize_sql(sql)
        if "discovery_alert WHERE id" in norm:
            return [alert_row]
        if "source_config FROM topic" in norm:
            return [{"source_config": None}]
        return []

    def fake_transaction(writes):
        captured_transactions.append(
            [(_normalize_sql(sql), params) for sql, params in writes]
        )

    _patch_promote_deps(
        monkeypatch,
        fake_query,
        fake_transaction,
        lambda title, category=None: 42,
    )

    alerts.promote_alert(10, alerts.PromoteRequest(auto_setup=False))

    writes = captured_transactions[0]
    source_config_updates = [
        params for sql, params in writes if "UPDATE topic SET source_config" in sql
    ]
    assert source_config_updates, "expected source_config update in transaction"
    assert '"reddit"' in source_config_updates[-1][0]


def test_promote_kindle_alert_uses_tracking_category_and_persists_it(monkeypatch):
    captured_transactions: list[list[tuple[str, list | None]]] = []
    captured_create_category: list[str | None] = []

    alert_row = {
        "id": 15,
        "source": "kindle",
        "source_ref": {"asin": "B000ROM"},
        "subject_title": "Romance Book",
        "subject_type": "book",
    }

    def fake_query(sql, params=None):
        norm = _normalize_sql(sql)
        if "discovery_alert WHERE id" in norm:
            return [alert_row]
        if "source_config FROM topic" in norm:
            return [{"source_config": None}]
        return []

    def fake_transaction(writes):
        captured_transactions.append(
            [(_normalize_sql(sql), params) for sql, params in writes]
        )

    def fake_create_topic(title, category=None):
        captured_create_category.append(category)
        return 52

    _patch_promote_deps(monkeypatch, fake_query, fake_transaction, fake_create_topic)
    monkeypatch.setattr(
        alerts,
        "_build_book_summary",
        lambda asin: {"tracking_category": "Romance"} if asin == "B000ROM" else None,
    )

    result = alerts.promote_alert(15, alerts.PromoteRequest(auto_setup=False))

    assert result["topic_id"] == 52
    assert captured_create_category == ["Romance"]
    assert len(captured_transactions) == 1
    writes = captured_transactions[0]
    assert any(
        "UPDATE topic SET category = %s, updated_at = NOW() WHERE id = %s" == sql
        and params == ["Romance", 52]
        for sql, params in writes
    )


def test_promote_tiktok_group_backfills_outside_transaction(monkeypatch):
    captured_transactions: list[list] = []
    backfill_calls: list = []

    alert_row = {
        "id": 20,
        "source": "tiktok_group",
        "source_ref": {"group_id": 5},
        "subject_title": "TikTok Topic",
        "subject_type": "hashtag",
    }

    def fake_query(sql, params=None):
        norm = _normalize_sql(sql)
        if "discovery_alert WHERE id" in norm:
            return [alert_row]
        if "source_config FROM topic" in norm:
            return [{"source_config": None}]
        return []

    def fake_transaction(writes):
        captured_transactions.append(writes)

    def fake_backfill(topic_id, group_ids):
        backfill_calls.append((topic_id, group_ids))

    _patch_promote_deps(
        monkeypatch,
        fake_query,
        fake_transaction,
        lambda title, category=None: 99,
        fake_backfill=fake_backfill,
    )

    alerts.promote_alert(20, alerts.PromoteRequest(auto_setup=False))

    assert len(captured_transactions) == 1
    assert len(backfill_calls) == 1
    assert backfill_calls[0] == (99, [5])


def test_promote_tiktok_book_uses_book_specific_backfill_outside_transaction(
    monkeypatch,
):
    captured_transactions: list[list] = []
    group_backfill_calls: list = []
    book_backfill_calls: list = []

    alert_row = {
        "id": 21,
        "source": "tiktok_book",
        "source_ref": {"group_ids": [8], "book_title": "Rare Blend"},
        "subject_title": "Rare Blend",
        "subject_type": "book",
    }

    def fake_query(sql, params=None):
        norm = _normalize_sql(sql)
        if "discovery_alert WHERE id" in norm:
            return [alert_row]
        if "source_config FROM topic" in norm:
            return [{"source_config": None}]
        return []

    def fake_transaction(writes):
        captured_transactions.append(writes)

    def fake_group_backfill(topic_id, group_ids):
        group_backfill_calls.append((topic_id, group_ids))

    def fake_book_backfill(topic_id, book_title, group_ids):
        book_backfill_calls.append((topic_id, book_title, group_ids))

    _patch_promote_deps(
        monkeypatch,
        fake_query,
        fake_transaction,
        lambda title, category=None: 77,
        fake_backfill=fake_group_backfill,
    )
    monkeypatch.setattr(
        promoter_mod,
        "backfill_tiktok_book_signals",
        fake_book_backfill,
        raising=False,
    )
    monkeypatch.setattr(
        alerts,
        "backfill_tiktok_book_signals",
        fake_book_backfill,
        raising=False,
    )

    alerts.promote_alert(21, alerts.PromoteRequest(auto_setup=False))

    assert len(captured_transactions) == 1
    assert group_backfill_calls == []
    assert book_backfill_calls == [(77, "Rare Blend", [8])]


def test_promote_instagram_group_uses_transaction(monkeypatch):
    captured_transactions: list[list] = []

    alert_row = {
        "id": 30,
        "source": "instagram_group",
        "source_ref": {"group_id": 7},
        "subject_title": "IG Topic",
        "subject_type": "hashtag",
    }

    def fake_query(sql, params=None):
        norm = _normalize_sql(sql)
        if "discovery_alert WHERE id" in norm:
            return [alert_row]
        if "source_config FROM topic" in norm:
            return [{"source_config": None}]
        return []

    def fake_transaction(writes):
        captured_transactions.append(
            [(_normalize_sql(sql), params) for sql, params in writes]
        )

    _patch_promote_deps(
        monkeypatch, fake_query, fake_transaction, lambda title, category=None: 55
    )

    result = alerts.promote_alert(30, alerts.PromoteRequest(auto_setup=False))

    assert result["topic_id"] == 55
    assert len(captured_transactions) == 1
    writes = captured_transactions[0]
    sqls = [sql for sql, _ in writes]

    assert any("instagram_hashtag_group" in s for s in sqls)
    assert any("topic_watchlist" in s for s in sqls)
    assert any("status = 'promoted'" in s for s in sqls)


def test_transaction_failure_does_not_leave_alert_promoted(monkeypatch):
    create_topic_calls: list = []
    committed_writes: list[tuple[str, list | None]] = []

    alert_row = {
        "id": 40,
        "source": "kindle",
        "source_ref": {"asin": "B000FAIL"},
        "subject_title": "Fail Book",
        "subject_type": "book",
    }

    def fake_query(sql, params=None):
        norm = _normalize_sql(sql)
        if "discovery_alert WHERE id" in norm:
            return [alert_row]
        if "source_config FROM topic" in norm:
            return [{"source_config": None}]
        return []

    def fake_create_topic(title, category=None):
        create_topic_calls.append(title)
        return 77

    def fake_transaction(writes):
        raise HTTPException(status_code=500, detail="An internal error occurred.")

    def fake_write(sql, params=None):
        committed_writes.append((_normalize_sql(sql), params))

    _patch_promote_deps(
        monkeypatch, fake_query, fake_transaction, fake_create_topic, fake_write
    )

    with pytest.raises(HTTPException) as exc_info:
        alerts.promote_alert(40, alerts.PromoteRequest(auto_setup=False))

    assert exc_info.value.status_code == 500
    assert len(create_topic_calls) == 1
    assert len(committed_writes) == 0


def test_alert_promoted_write_is_inside_transaction(monkeypatch):
    captured_transaction_writes: list[list[tuple[str, list | None]]] = []

    alert_row = {
        "id": 50,
        "source": "kindle",
        "source_ref": {"asin": "B000CHECK"},
        "subject_title": "Check Book",
        "subject_type": "book",
    }

    def fake_query(sql, params=None):
        norm = _normalize_sql(sql)
        if "discovery_alert WHERE id" in norm:
            return [alert_row]
        if "source_config FROM topic" in norm:
            return [{"source_config": None}]
        return []

    def fake_transaction(writes):
        captured_transaction_writes.append(
            [(_normalize_sql(sql), params) for sql, params in writes]
        )

    _patch_promote_deps(
        monkeypatch, fake_query, fake_transaction, lambda title, category=None: 88
    )

    alerts.promote_alert(50, alerts.PromoteRequest(auto_setup=False))

    assert len(captured_transaction_writes) == 1
    writes = captured_transaction_writes[0]
    sqls = [sql for sql, _ in writes]
    assert any("status = 'promoted'" in s for s in sqls)
    assert any("topic_watchlist" in s for s in sqls)
