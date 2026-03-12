try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ModuleNotFoundError as e:
    raise ModuleNotFoundError(
        "No module named 'psycopg2'. This project expects dependencies to be installed in its environment "
        "(e.g. run `uv sync`, then start the dashboard with `just run` / `uv run python -m streamlit ...`)."
    ) from e
import json
import logging
import os
from contextlib import contextmanager

from config.settings import DATABASE_URL

logger = logging.getLogger(__name__)

_pool = None

_POOL_MIN = int(os.getenv("DB_POOL_MIN", "1"))
_POOL_MAX = int(os.getenv("DB_POOL_MAX", "10"))


def _get_pool():
    global _pool
    if _pool is None:
        from psycopg2.pool import ThreadedConnectionPool

        _pool = ThreadedConnectionPool(_POOL_MIN, _POOL_MAX, DATABASE_URL)
    return _pool


def _validate_connection(conn):
    try:
        conn.isolation_level
        cur = conn.cursor()
        cur.execute("SELECT 1")
        cur.close()
        return True
    except Exception:
        return False


def get_connection():
    conn = _get_pool().getconn()
    if conn.closed or not _validate_connection(conn):
        logger.warning("Stale DB connection detected, replacing.")
        try:
            conn.close()
        except Exception:
            pass
        _get_pool().putconn(conn, close=True)
        conn = _get_pool().getconn()
    try:
        from psycopg2.extras import register_default_json, register_default_jsonb

        register_default_json(conn, loads=json.loads)
        register_default_jsonb(conn, loads=json.loads)
    except Exception:
        logger.debug("JSON handler registration skipped (already registered).")
    return conn


def _return_connection(conn):
    try:
        _get_pool().putconn(conn)
    except Exception:
        logger.warning("Failed to return connection to pool, closing it.")
        try:
            conn.close()
        except Exception:
            pass


@contextmanager
def get_cursor(commit=True):
    conn = get_connection()
    try:
        cur = conn.cursor(cursor_factory=RealDictCursor)
        yield cur
        if commit:
            conn.commit()
        else:
            conn.rollback()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        _return_connection(conn)


def execute_query(query, params=None):
    with get_cursor(commit=False) as cur:
        cur.execute(query, params)
        try:
            return cur.fetchall()
        except psycopg2.ProgrammingError:
            return []


def execute_write(query, params=None):
    with get_cursor(commit=True) as cur:
        cur.execute(query, params)
        try:
            return cur.fetchall()
        except psycopg2.ProgrammingError:
            return []


def execute_batch(query, params_list):
    total = len(params_list)
    try:
        with get_cursor(commit=True) as cur:
            for params in params_list:
                cur.execute(query, params)
        return total
    except (psycopg2.InterfaceError, psycopg2.OperationalError):
        raise
    except Exception:
        logger.warning(
            "Batch write failed (%d rows), falling back to row-by-row",
            total,
        )
        failed = 0
        last_err = None
        for params in params_list:
            try:
                with get_cursor(commit=True) as cur:
                    cur.execute(query, params)
            except (psycopg2.InterfaceError, psycopg2.OperationalError):
                raise
            except Exception as row_err:
                failed += 1
                last_err = row_err
                logger.error("Row write failed (skipping): %s", row_err)
        if failed == total:
            raise last_err
        return total - failed


def init_db():
    import os

    schema_path = os.path.join(os.path.dirname(__file__), "schema.sql")
    with open(schema_path, encoding="utf-8") as f:
        schema_sql = f.read()
    with get_cursor(commit=True) as cur:
        cur.execute(schema_sql)
    logger.info("Database schema initialized")
