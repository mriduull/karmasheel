"""Optional background warm-up of semantic retrieval in a serving process.

Only ``config/wsgi.py`` and the Gunicorn hook in ``gunicorn.conf.py`` call :func:`start`, so
tests, management commands and the autoreloader's parent process never do. It must not run in
a process that forks workers later: PyTorch's threads do not survive a fork, and workers hang.
"""

import logging
import os
import threading
import time

from django.conf import settings
from django.db import connections

from . import semantic_candidates
from .esco_services import exact_esco_concepts

logger = logging.getLogger(__name__)

SAMPLE = "house cleaning"  # synthetic; never user text

_START_LOCK = threading.Lock()
_started_in = None  # id of the process that already started its warm-up


def warm_up():
    """Load what the first analysis needs and return the resulting status. Never raises."""
    began = time.monotonic()
    try:
        exact_esco_concepts([SAMPLE])
    except Exception as exc:  # the first request loads the labels instead
        logger.warning("Warm-up could not load the ESCO labels (%s).", type(exc).__name__)
    # The request path itself: same locks, checks, fallback and retry delay.
    semantic_candidates.retrieve_skill_candidates([(SAMPLE, SAMPLE)])
    status = semantic_candidates.status()
    logger.info("Semantic warm-up finished: %s after %.1f s.", status, time.monotonic() - began)
    return status


def _run():
    try:
        warm_up()
    finally:
        connections.close_all()  # this thread's own database connections


def start():
    """Start the warm-up thread at most once per process. Return whether it was started."""
    global _started_in
    if not (semantic_candidates.is_enabled() and settings.EMBEDDINGS.get("PRELOAD")):
        return False
    with _START_LOCK:
        if _started_in == os.getpid():
            return False
        _started_in = os.getpid()
    try:
        threading.Thread(target=_run, name="semantic-warmup", daemon=True).start()
    except RuntimeError:  # no thread available: load on the first request instead
        logger.warning("The semantic warm-up thread could not start.")
        return False
    return True
