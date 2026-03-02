import logging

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
