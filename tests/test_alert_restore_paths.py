from api.helpers import WatchlistStateRequest, WatchlistUpdate
from api.routes import alerts, topics, watchlist


def _normalize_sql(sql: str) -> str:
    return " ".join(sql.split())


def test_update_alert_status_restores_topic_linked_alert_to_promoted(monkeypatch):
    captured_writes: list[list[tuple[str, list | None]]] = []

    def fake_query(sql, params=None):
        assert "SELECT id, topic_id FROM discovery_alert" in _normalize_sql(sql)
        assert params == [123]
        return [{"id": 123, "topic_id": 456}]

    def fake_transaction(writes):
        captured_writes.append(
            [(_normalize_sql(sql), params) for sql, params in writes]
        )

    monkeypatch.setattr(alerts, "_safe_query", fake_query)
    monkeypatch.setattr(alerts, "_safe_transaction", fake_transaction)

    response = alerts.update_alert_status(123, alerts.AlertStatusUpdate(status="new"))

    assert response == {"ok": True}
    assert captured_writes == [
        [
            (
                "UPDATE discovery_alert SET status = 'promoted', updated_at = NOW() WHERE id = %s",
                [123],
            ),
            (
                "UPDATE topic_watchlist SET is_active = TRUE WHERE topic_id = %s",
                [456],
            ),
            (
                "UPDATE discovery_alert SET status = 'archived', updated_at = NOW() WHERE topic_id = %s AND id != %s AND status = 'dismissed'",
                [456, 123],
            ),
        ]
    ]


def test_watchlist_add_archives_dismissed_topic_alerts(monkeypatch):
    captured_writes: list[list[tuple[str, list | None]]] = []

    def fake_transaction(writes):
        captured_writes.append(
            [(_normalize_sql(sql), params) for sql, params in writes]
        )

    monkeypatch.setattr(watchlist, "watchlist_supported", lambda: True)
    monkeypatch.setattr(watchlist, "_safe_transaction", fake_transaction)

    response = watchlist.watchlist_add(WatchlistUpdate(topic_ids=[456]))

    assert response == {"ok": True}
    assert captured_writes == [
        [
            (
                "INSERT INTO topic_watchlist (topic_id, is_active, added_at) VALUES (%s, TRUE, NOW()) ON CONFLICT (topic_id) DO UPDATE SET is_active = TRUE",
                [456],
            ),
            (
                "UPDATE discovery_alert SET status = 'archived', updated_at = NOW() WHERE topic_id = ANY(%s) AND status = 'dismissed'",
                [[456]],
            ),
        ]
    ]


def test_topic_watchlist_activate_archives_dismissed_alerts(monkeypatch):
    captured_writes: list[list[tuple[str, list | None]]] = []

    def fake_transaction(writes):
        captured_writes.append(
            [(_normalize_sql(sql), params) for sql, params in writes]
        )

    monkeypatch.setattr(watchlist, "watchlist_supported", lambda: True)
    monkeypatch.setattr(topics, "_safe_transaction", fake_transaction)

    response = topics.topic_watchlist_set(456, WatchlistStateRequest(active=True))

    assert response == {"ok": True}
    assert captured_writes == [
        [
            (
                "INSERT INTO topic_watchlist (topic_id, is_active, added_at) VALUES (%s, TRUE, NOW()) ON CONFLICT (topic_id) DO UPDATE SET is_active = TRUE",
                [456],
            ),
            (
                "UPDATE discovery_alert SET status = 'archived', updated_at = NOW() WHERE topic_id = %s AND status = 'dismissed'",
                [456],
            ),
        ]
    ]


def test_watchlist_remove_dismisses_new_and_promoted_alerts(monkeypatch):
    captured_writes: list[list[tuple[str, list | None]]] = []

    def fake_transaction(writes):
        captured_writes.append(
            [(_normalize_sql(sql), params) for sql, params in writes]
        )

    monkeypatch.setattr(watchlist, "watchlist_supported", lambda: True)
    monkeypatch.setattr(watchlist, "_safe_transaction", fake_transaction)

    response = watchlist.watchlist_remove(WatchlistUpdate(topic_ids=[456]))

    assert response == {"ok": True}
    assert captured_writes == [
        [
            (
                "UPDATE topic_watchlist SET is_active = FALSE WHERE topic_id = ANY(%s)",
                [[456]],
            ),
            (
                "UPDATE discovery_alert SET status = 'dismissed', updated_at = NOW() WHERE topic_id = ANY(%s) AND status IN ('new', 'promoted')",
                [[456]],
            ),
        ]
    ]


def test_topic_watchlist_deactivate_dismisses_new_and_promoted_alerts(monkeypatch):
    captured_writes: list[list[tuple[str, list | None]]] = []

    def fake_transaction(writes):
        captured_writes.append(
            [(_normalize_sql(sql), params) for sql, params in writes]
        )

    monkeypatch.setattr(watchlist, "watchlist_supported", lambda: True)
    monkeypatch.setattr(topics, "_safe_transaction", fake_transaction)

    response = topics.topic_watchlist_set(456, WatchlistStateRequest(active=False))

    assert response == {"ok": True}
    assert captured_writes == [
        [
            (
                "UPDATE topic_watchlist SET is_active = FALSE WHERE topic_id = %s",
                [456],
            ),
            (
                "UPDATE discovery_alert SET status = 'dismissed', updated_at = NOW() WHERE topic_id = %s AND status IN ('new', 'promoted')",
                [456],
            ),
        ]
    ]
