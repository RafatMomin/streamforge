"""Create the bucket if it does not exist (idempotent). Run once at stack start-up:

    python -m app.storage.init

Retries for a while because the storage service may still be booting.
"""

from __future__ import annotations

import logging
import sys
import time

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.storage import get_storage

logger = logging.getLogger("storage.init")


def main(attempts: int = 30, delay: float = 2.0) -> int:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    storage = get_storage()
    for attempt in range(1, attempts + 1):
        try:
            storage.ensure_bucket()
            storage.ping()
            logger.info("bucket ready", extra={"bucket": storage.bucket})
            return 0
        except Exception as exc:
            logger.warning("storage not ready (attempt %d/%d): %s", attempt, attempts, exc)
            time.sleep(delay)
    logger.error("giving up: storage never became ready")
    return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
