"""Serialize accepted history snapshots without doing disk I/O on the UI owner."""
import logging
from copy import deepcopy
from queue import Queue
from threading import Lock, Thread, current_thread

_log = logging.getLogger(__name__)
_active = set()
_active_lock = Lock()


class HistoryWriter:
    def __init__(self, write):
        self._write = write
        self._queue = Queue()
        self._lock = Lock()
        self._thread = None
        self._closed = False
        with _active_lock:
            _active.add(self)

    def submit(self, entries):
        snapshots = tuple(deepcopy(entry) for entry in entries)
        if not snapshots:
            return
        with self._lock:
            if self._closed:
                raise RuntimeError('History writer is closed')
            if self._thread is None:
                self._thread = Thread(target=self._run, name='anyplay-history-save', daemon=True)
                self._thread.start()
            self._queue.put_nowait(snapshots)

    def _run(self):
        while True:
            entries = self._queue.get()
            try:
                if entries is None:
                    return
                # The storage transaction merges against current progress; this
                # is not a replacement of the entire old history snapshot.
                self._write(entries)
            except Exception:
                _log.warning('Background history save failed', exc_info=True)
            finally:
                self._queue.task_done()

    def close(self):
        with self._lock:
            if not self._closed:
                self._closed = True
                if self._thread is not None:
                    self._queue.put_nowait(None)
            thread = self._thread
        if thread is not None and thread is not current_thread():
            thread.join()
        with _active_lock:
            _active.discard(self)


def flush_history_writes():
    with _active_lock:
        writers = tuple(_active)
    for writer in writers:
        writer.close()
