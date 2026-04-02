try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ModuleNotFoundError as e:
    raise ModuleNotFoundError(
        "No module named 'psycopg2'. This project expects dependencies to be installed in its environment "
        "(e.g. run `uv sync`, then start the API with `just api`)."
    ) from e
import json
import logging
import os
import re
from contextlib import contextmanager

from config.settings import DATABASE_URL

logger = logging.getLogger(__name__)

_pool = None

_POOL_MIN = int(os.getenv("DB_POOL_MIN", "1"))
_POOL_MAX = int(os.getenv("DB_POOL_MAX", "10"))
_MUTATING_SQL_PREFIXES = {
    "ALTER",
    "CREATE",
    "DELETE",
    "DROP",
    "INSERT",
    "TRUNCATE",
    "UPDATE",
}


def _strip_leading_sql_comments(query):
    text = query or ""
    while True:
        stripped = re.sub(r"^\s+", "", text)
        if stripped.startswith("/*"):
            end = stripped.find("*/")
            if end == -1:
                return stripped
            text = stripped[end + 2 :]
            continue
        if stripped.startswith("--"):
            newline = stripped.find("\n")
            if newline == -1:
                return ""
            text = stripped[newline + 1 :]
            continue
        return stripped


def _get_pool():
    global _pool
    if _pool is None:
        from psycopg2.pool import ThreadedConnectionPool

        _pool = ThreadedConnectionPool(_POOL_MIN, _POOL_MAX, DATABASE_URL)
    return _pool


def get_connection():
    conn = _get_pool().getconn()
    if conn.closed:
        logger.warning("Got closed connection from pool, replacing.")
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


def _leading_sql_keyword(query):
    text = _strip_leading_sql_comments(query)
    if not text:
        return ""
    match = re.match(r"([A-Za-z]+)", text)
    if match is None:
        return ""
    return match.group(1).upper()


def _scrub_sql_literals(query):
    text = _strip_leading_sql_comments(query)
    text = re.sub(r"'([^']|'')*'", "''", text)
    text = re.sub(r'"([^"]|"")*"', '""', text)
    return text


def _assert_read_only_query(query):
    keyword = _leading_sql_keyword(query)
    if keyword in _MUTATING_SQL_PREFIXES:
        raise ValueError(
            "execute_query() only supports read-only SQL. Use execute_write() for mutating statements."
        )
    if keyword == "WITH":
        scrubbed = _scrub_sql_literals(query).upper()
        for prefix in _MUTATING_SQL_PREFIXES:
            if re.search(rf"\b{prefix}\b", scrubbed):
                raise ValueError(
                    "execute_query() only supports read-only SQL. Use execute_write() for mutating statements."
                )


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
    _assert_read_only_query(query)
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
    with get_cursor(commit=True) as cur:
        for params in params_list:
            cur.execute(query, params)
    return total


def init_db():
    import os

    schema_path = os.path.join(os.path.dirname(__file__), "schema.sql")
    with open(schema_path, encoding="utf-8") as f:
        schema_sql = f.read()
    with get_cursor(commit=True) as cur:
        cur.execute(schema_sql)
    logger.info("Database schema initialized")
