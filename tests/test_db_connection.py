import pytest

from db import connection as conn_mod


class FakeCursor:
    def __init__(self, fetch_result=None, fetch_error=None):
        self.fetch_result = fetch_result or []
        self.fetch_error = fetch_error
        self.executed = []

    def execute(self, query, params=None):
        self.executed.append((query, params))

    def fetchall(self):
        if self.fetch_error is not None:
            raise self.fetch_error
        return self.fetch_result

    def close(self):
        pass


class FakeConn:
    closed = False

    def __init__(self, cursor):
        self._cursor = cursor
        self.commits = 0
        self.rollbacks = 0

    def cursor(self, **_kwargs):
        return self._cursor

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def _install_fake_connection(monkeypatch, cursor):
    fake_conn = FakeConn(cursor)
    monkeypatch.setattr(conn_mod, "get_connection", lambda: fake_conn)
    monkeypatch.setattr(conn_mod, "_return_connection", lambda _conn: None)
    return fake_conn


@pytest.mark.parametrize(
    "query",
    [
        "UPDATE topic SET name = %s WHERE id = %s",
        " INSERT INTO topic(name) VALUES (%s)",
        "\nDELETE FROM topic WHERE id = %s",
        "ALTER TABLE topic ADD COLUMN slug text",
        "/* comment */ UPDATE topic SET name = %s WHERE id = %s",
        "-- comment\nUPDATE topic SET name = %s WHERE id = %s",
        "WITH changed AS (UPDATE topic SET name = %s WHERE id = %s RETURNING id) SELECT id FROM changed",
    ],
)
def test_execute_query_rejects_mutating_sql(monkeypatch, query):
    cursor = FakeCursor()
    fake_conn = _install_fake_connection(monkeypatch, cursor)

    with pytest.raises(ValueError, match="execute_write"):
        conn_mod.execute_query(query, ["value", 1])

    assert cursor.executed == []
    assert fake_conn.commits == 0
    assert fake_conn.rollbacks == 0


def test_execute_write_allows_mutating_sql(monkeypatch):
    cursor = FakeCursor(fetch_error=conn_mod.psycopg2.ProgrammingError("no rows"))
    fake_conn = _install_fake_connection(monkeypatch, cursor)

    result = conn_mod.execute_write(
        "UPDATE topic SET name = %s WHERE id = %s", ["x", 1]
    )

    assert result == []
    assert cursor.executed == [("UPDATE topic SET name = %s WHERE id = %s", ["x", 1])]
    assert fake_conn.commits == 1
    assert fake_conn.rollbacks == 0


def test_execute_query_still_allows_selects(monkeypatch):
    cursor = FakeCursor(fetch_result=[{"id": 1, "name": "Fourth Wing"}])
    fake_conn = _install_fake_connection(monkeypatch, cursor)

    result = conn_mod.execute_query("SELECT id, name FROM topic WHERE id = %s", [1])

    assert result == [{"id": 1, "name": "Fourth Wing"}]
    assert cursor.executed == [("SELECT id, name FROM topic WHERE id = %s", [1])]
    assert fake_conn.commits == 0
    assert fake_conn.rollbacks == 1
