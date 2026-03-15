import pytest

from db import connection as conn_mod


class FakeCursor:
    def __init__(self, fail_on_index=None):
        self.executed = []
        self.fail_on_index = fail_on_index
        self._call_count = 0

    def execute(self, query, params=None):
        if self.fail_on_index is not None and self._call_count == self.fail_on_index:
            raise ValueError("simulated row error")
        self._call_count += 1
        self.executed.append((query, params))

    def close(self):
        pass


class TestExecuteBatch:
    def test_commits_all_rows_atomically(self, monkeypatch):
        cursor = FakeCursor()
        committed = []

        class FakeConn:
            closed = False

            def cursor(self, **kw):
                return cursor

            def commit(self):
                committed.append(True)

            def rollback(self):
                pass

        fake_conn = FakeConn()
        monkeypatch.setattr(conn_mod, "get_connection", lambda: fake_conn)
        monkeypatch.setattr(conn_mod, "_return_connection", lambda c: None)

        result = conn_mod.execute_batch("INSERT INTO t VALUES (%s)", [[1], [2], [3]])
        assert result == 3
        assert len(cursor.executed) == 3
        assert len(committed) == 1

    def test_rolls_back_all_on_mid_batch_failure(self, monkeypatch):
        cursor = FakeCursor(fail_on_index=1)
        rolled_back = []

        class FakeConn:
            closed = False

            def cursor(self, **kw):
                return cursor

            def commit(self):
                pass

            def rollback(self):
                rolled_back.append(True)

        fake_conn = FakeConn()
        monkeypatch.setattr(conn_mod, "get_connection", lambda: fake_conn)
        monkeypatch.setattr(conn_mod, "_return_connection", lambda c: None)

        with pytest.raises(ValueError, match="simulated row error"):
            conn_mod.execute_batch("INSERT INTO t VALUES (%s)", [[1], [2], [3]])
        assert len(rolled_back) == 1
        assert len(cursor.executed) == 1
