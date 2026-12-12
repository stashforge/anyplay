"""Caller-scoped wall-clock budget shared by background HTTP attempts."""
from contextlib import contextmanager
from contextvars import ContextVar
import time
import logging

_deadline = ContextVar('request_deadline', default=None)


class RequestDeadlineExceeded(TimeoutError):
    pass


@contextmanager
def request_budget(seconds):
    deadline = time.monotonic() + seconds
    parent = _deadline.get()
    token = _deadline.set(min(parent, deadline) if parent is not None else deadline)
    try:
        yield
    finally:
        _deadline.reset(token)


def has_request_deadline():
    return _deadline.get() is not None


def remaining_timeout(timeout):
    deadline = _deadline.get()
    if deadline is None:
        return timeout
    remaining = deadline - time.monotonic()
    if remaining < .001:
        raise RequestDeadlineExceeded('Provider request deadline exceeded')
    return min(timeout, remaining)


@contextmanager
def playback_budget(provider, stage):
    """Bound opted-in metadata/mirror work, never the media playback itself."""
    from .timeout_policy import (
        PLAYBACK_DEADLINE_PROVIDERS, PLAYBACK_METADATA_SECONDS, PLAYBACK_MIRROR_SECONDS,
    )
    if provider not in PLAYBACK_DEADLINE_PROVIDERS:
        yield
        return
    seconds = PLAYBACK_METADATA_SECONDS if stage == "metadata" else PLAYBACK_MIRROR_SECONDS
    began = time.monotonic()
    logger = logging.getLogger(__name__)
    with request_budget(seconds):
        logger.debug("Playback request deadline started: provider=%s stage=%s budget_seconds=%.3f",
                     provider, stage, remaining_timeout(seconds))
        try:
            yield
            remaining_timeout(seconds)
        finally:
            logger.debug("Playback request deadline ended: provider=%s stage=%s elapsed_ms=%.1f",
                         provider, stage, (time.monotonic() - began) * 1000)
