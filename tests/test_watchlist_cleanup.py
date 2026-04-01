from api.helpers import WatchlistUpdate
from api.routes import alerts, watchlist


def _normalize_sql(sql: str) -> str:
    return " ".join(sql.split())


def test_watchlist_add_archives_dismissed_alerts_for_reactivated_topics(monkeypatch):
    captured_writes = []

    monkeypatch.setattr(watchlist, "watchlist_supported", lambda: True)
    monkeypatch.setattr(
        watchlist,
        "_safe_transaction",
        lambda writes: captured_writes.extend(writes),
    )

    response = watchlist.watchlist_add(WatchlistUpdate(topic_ids=[17]))

    assert response == {"ok": True}
    normalized = [_normalize_sql(sql) for sql, _params in captured_writes]
    assert any("INSERT INTO topic_watchlist" in sql for sql in normalized)
    assert any(
        "UPDATE discovery_alert SET status = 'archived', updated_at = NOW() WHERE topic_id = ANY(%s) AND status = 'dismissed'"
        in sql
        for sql in normalized
    )


def test_reopening_alert_promotes_it_and_archives_other_dismissed_duplicates(monkeypatch):
    captured_writes = []

    monkeypatch.setattr(
        alerts,
        "_safe_query",
        lambda sql, params=None: [{"id": 88, "topic_id": 17}],
    )
    monkeypatch.setattr(
        alerts,
        "_safe_transaction",
        lambda writes: captured_writes.extend(writes),
    )

    response = alerts.update_alert_status(88, alerts.AlertStatusUpdate(status="new"))

    assert response == {"ok": True}
    normalized = [_normalize_sql(sql) for sql, _params in captured_writes]
    assert any(
        "UPDATE discovery_alert SET status = 'promoted', updated_at = NOW() WHERE id = %s"
        in sql
        for sql in normalized
    )
    assert any(
        "UPDATE topic_watchlist SET is_active = TRUE WHERE topic_id = %s"
        in sql
        for sql in normalized
    )
    assert any(
        "UPDATE discovery_alert SET status = 'archived', updated_at = NOW() WHERE topic_id = %s AND id != %s AND status = 'dismissed'"
        in sql
        for sql in normalized
    )
