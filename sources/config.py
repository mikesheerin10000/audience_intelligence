import logging
from datetime import date

from db.connection import execute_query

logger = logging.getLogger(__name__)


def get_source_config(topic_id, source_key):
    rows = execute_query(
        "SELECT source_config->%s AS cfg FROM topic WHERE id = %s",
        (source_key, topic_id),
    )
    if rows and rows[0]["cfg"]:
        return rows[0]["cfg"]
    return None


def already_measured_today(topic_id, source, snapshot_date=None):
    snapshot_date = snapshot_date or date.today()
    rows = execute_query(
        """
        SELECT 1 FROM signal_snapshot
        WHERE topic_id = %s AND source = %s AND snapshot_date = %s
        LIMIT 1
        """,
        (topic_id, source, snapshot_date),
    )
    return bool(rows)
