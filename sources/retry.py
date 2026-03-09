import logging
import random
import time
from functools import wraps

import requests

logger = logging.getLogger(__name__)

TRANSIENT_STATUS_CODES = {429, 500, 502, 503}
DEFAULT_MAX_RETRIES = 3
DEFAULT_BACKOFF_BASE = 2.0


def retry_on_transient(
    max_retries=DEFAULT_MAX_RETRIES, backoff_base=DEFAULT_BACKOFF_BASE
):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            last_exc = None
            for attempt in range(max_retries):
                try:
                    return fn(*args, **kwargs)
                except requests.exceptions.HTTPError as exc:
                    last_exc = exc
                    status = getattr(exc.response, "status_code", None)
                    if status not in TRANSIENT_STATUS_CODES:
                        raise
                    if attempt < max_retries - 1:
                        wait = backoff_base**attempt + random.uniform(0, 1)
                        logger.warning(
                            "%s HTTP %s (attempt %d/%d), retrying in %.1fs",
                            fn.__qualname__,
                            status,
                            attempt + 1,
                            max_retries,
                            wait,
                        )
                        time.sleep(wait)
                except (
                    requests.exceptions.ConnectionError,
                    requests.exceptions.Timeout,
                ) as exc:
                    last_exc = exc
                    if attempt < max_retries - 1:
                        wait = backoff_base**attempt + random.uniform(0, 1)
                        logger.warning(
                            "%s %s (attempt %d/%d), retrying in %.1fs",
                            fn.__qualname__,
                            type(exc).__name__,
                            attempt + 1,
                            max_retries,
                            wait,
                        )
                        time.sleep(wait)
            raise last_exc

        return wrapper

    return decorator
