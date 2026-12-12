"""Bounded, detached automatic History checks with incremental completion."""
from __future__ import annotations

import logging
import time
from collections import OrderedDict, deque
from concurrent.futures import FIRST_COMPLETED, TimeoutError, wait
from copy import deepcopy
from threading import Lock

from ..core.workers import DaemonExecutor
from ..services.timeout_policy import (
    HISTORY_AUTO_BATCH_SECONDS as AUTO_BATCH_SECONDS,
    HISTORY_AUTO_CHECK_SECONDS as AUTO_CHECK_SECONDS,
    PROVIDER_REQUEST_SECONDS,
)

_LOG = logging.getLogger(__name__)
_running = {}
_lock = Lock()


class RefreshProgress:
    """Small locked snapshot; worker diagnostics never mutate live UI state."""
    def __init__(self):
        self._lock = Lock()
        self._detail = "metadata"

    def update(self, *, providers=(), queued=0, failed=0, skipped=0):
        parts = [f"{len(providers)} active", f"{queued} queued"]
        if providers:
            parts.append(", ".join(providers))
        if failed:
            parts.append(f"{failed} failed")
        if skipped:
            parts.append(f"{skipped} skipped")
        with self._lock:
            self._detail = " · ".join(parts)

    def detail(self):
        with self._lock:
            return self._detail


def _start_call(key, value, function, *, budget=PROVIDER_REQUEST_SECONDS):
    # Keep overdue jobs registered until they actually exit. This also limits
    # network concurrency across overlapping automatic/explicit batches.
    with _lock:
        for old_key, future in tuple(_running.items()):
            if future.done():
                _running.pop(old_key, None)
        if key in _running:
            raise TimeoutError("An earlier background check is still running")
        if key != "tracker" and sum(item != "tracker" for item in _running) >= 3:
            raise TimeoutError("Background provider slots are still occupied")
        executor = DaemonExecutor(max_workers=1, max_pending=1)
        candidate = deepcopy(value)

        def run():
            began = time.monotonic()
            _LOG.debug("History refresh call started: provider=%s", key)
            try:
                from ..services.request_deadline import request_budget
                with request_budget(budget):
                    function(candidate)
                return candidate
            finally:
                _LOG.debug("History refresh call ended: provider=%s elapsed_ms=%.1f", key,
                           (time.monotonic() - began) * 1000)

        future = executor.submit(run)
        _running[key] = future
        executor.shutdown(wait=False)
        return future


def _call(key, value, function, timeout):
    return _start_call(key, value, function, budget=timeout if timeout is not None else PROVIDER_REQUEST_SECONDS).result(timeout=timeout)


def _deferred(entry, error, *, attempted=False):
    show = entry.setdefault("show", {})
    if attempted:
        show["_provider_catalog_attempted_at"] = int(time.time())
        show["_provider_catalog_failed_at"] = show["_provider_catalog_attempted_at"]
    show["_provider_catalog_refresh_error"] = error
    return entry


def refresh_entries(entries, *, enrich, refresh, needs_provider, automatic=True, active=lambda: True, progress=None):
    """Yield each completed/skipped title; all network calls own detached data."""
    deadline = time.monotonic() + AUTO_BATCH_SECONDS if automatic else float("inf")
    prepared = deepcopy(entries)
    if not active():
        return
    try:
        prepared = _call("tracker", prepared, enrich, AUTO_CHECK_SECONDS if automatic else None)
    except Exception:
        _LOG.debug("History metadata batch incomplete; continuing provider checks", exc_info=True)
    from ..domain.titles import title_provider_key
    if automatic:
        from ..domain.history import history_refresh_priority
        queue_now = time.time()
        prepared.sort(key=lambda row: history_refresh_priority(row, now=queue_now))
        _LOG.debug("History automatic refresh priority order: %s",
                   [(row.get("show", {}).get("_id"), history_refresh_priority(row, now=queue_now)[0])
                    for row in prepared[:8]])

    queues = OrderedDict()
    for entry in prepared:
        if not active():
            return
        if not needs_provider(entry):
            yield entry
        else:
            provider = title_provider_key(entry.get("show") or {})
            queues.setdefault(provider, deque()).append(entry)

    unavailable = set()
    running = {}
    failed = skipped = 0
    progress = progress or RefreshProgress()
    deferred = "Automatic check deferred after provider timeout or batch limit; refresh to retry"
    while queues or running:
        if not active():
            return
        now = time.monotonic()
        # Complete whichever provider finishes first, regardless of input order.
        for future, (provider, original, expires) in tuple(running.items()):
            if not future.done() and now < expires:
                continue
            running.pop(future)
            try:
                if not future.done():
                    raise TimeoutError("Automatic provider check timed out; refresh to retry")
                result = future.result()
                if automatic and (result.get("show") or {}).get("_provider_catalog_failed_at"):
                    unavailable.add(provider)
                    failed += 1
                yield result
            except Exception as exc:
                unavailable.add(provider)
                failed += 1
                _LOG.debug("History provider check incomplete: provider=%s", provider, exc_info=True)
                yield _deferred(original, str(exc) or deferred, attempted=True)

        busy = {provider for provider, _, _ in running.values()}
        for provider in tuple(queues):
            queue = queues[provider]
            if automatic and (provider in unavailable or time.monotonic() >= deadline):
                while queue:
                    skipped += 1
                    yield _deferred(queue.popleft(), deferred)
                queues.pop(provider)
                continue
            if provider in busy or len(running) >= 3:
                continue
            original = queue.popleft()
            if not queue:
                queues.pop(provider)
            try:
                budget = min(AUTO_CHECK_SECONDS, max(.001, deadline - time.monotonic())) if automatic else PROVIDER_REQUEST_SECONDS
                future = _start_call(provider, original, refresh, budget=budget)
            except TimeoutError as exc:
                unavailable.add(provider)
                skipped += 1
                yield _deferred(original, str(exc))
                # Explicit retries also avoid spinning on an occupied provider.
                for remaining in queues.pop(provider, ()):
                    skipped += 1
                    yield _deferred(remaining, str(exc))
            else:
                expires = min(deadline, time.monotonic() + AUTO_CHECK_SECONDS) if automatic else float("inf")
                running[future] = (provider, original, expires)
                busy.add(provider)
        progress.update(providers=tuple(provider for provider, _, _ in running.values()),
                        queued=sum(map(len, queues.values())), failed=failed, skipped=skipped)
        if running:
            remaining = min(expires for _, _, expires in running.values()) - time.monotonic()
            wait(running, timeout=max(0, min(0.1, remaining)), return_when=FIRST_COMPLETED)
