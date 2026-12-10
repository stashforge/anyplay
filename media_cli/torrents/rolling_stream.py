"""Own an isolated bounded torrent stream and feed it player progress."""

import json
import logging
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import asdict

_log = logging.getLogger(__name__)


def _clean_abandoned(root):
    for path in root.parent.glob("stream-*"):
        marker = path / "owner.pid"
        if path == root or path.is_symlink() or not marker.is_file():
            continue
        try:
            pid = int(marker.read_text())
            if pid <= 0:
                continue
            os.kill(pid, 0)
        except ProcessLookupError:
            shutil.rmtree(path, ignore_errors=True)
        except (OSError, ValueError):
            continue


class RollingRuntime:
    def __init__(self, process, root):
        self.process, self.cache_root = process, root
        self.stopped = threading.Event()
        self.lock = threading.Lock()

    def send(self, message):
        with self.lock:
            if self.stopped.is_set():
                return
            try:
                self.process.stdin.write(json.dumps(message) + "\n")
                self.process.stdin.flush()
            except (OSError, ValueError):
                pass

    def bind_player(self, player):
        def monitor():
            while not self.stopped.wait(0.5):
                props = player.props
                self.send({"position": props.get("playback-time") or 0, "duration": props.get("duration") or 0})

        threading.Thread(target=monitor, daemon=True).start()

    def close(self):
        if self.stopped.is_set():
            return
        self.send({"stop": True})
        self.stopped.set()
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        for pipe in (self.process.stdin, self.process.stdout):
            if pipe:
                pipe.close()
        from .metadata import _helpers, _helpers_lock

        with _helpers_lock:
            _helpers.discard(self.process)
        shutil.rmtree(self.cache_root, ignore_errors=True)


def prepare_rolling_stream(stream, config, *, progress_callback=None, cancel_check=None):
    from .metadata import _helpers, _helpers_lock
    from .runtime import PreparedTorrentStream, TorrentCancelled, _make_cache_dir

    root = _make_cache_dir(config)
    (root / "owner.pid").write_text(str(os.getpid()))
    _clean_abandoned(root)
    try:
        process = subprocess.Popen(
            [sys.executable, "-m", "media_cli.torrents.rolling_worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise
    runtime = RollingRuntime(process, root)
    with _helpers_lock:
        _helpers.add(process)
    messages = queue.Queue()

    def read():
        for line in process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if "log" in event:
                _log.log(event.get("level", logging.WARNING), "Torrent stream: %s", event["log"])
            else:
                messages.put(line)
        messages.put(None)

    threading.Thread(target=read, daemon=True).start()
    options = asdict(config)
    options["cache_root"] = str(config.cache_root) if config.cache_root is not None else None
    runtime.send({"stream": stream, "config": options, "root": str(root), "debug": _log.isEnabledFor(logging.DEBUG)})
    deadline = time.monotonic() + config.metadata_timeout + 180
    try:
        if progress_callback:
            progress_callback("Torrent: fetching metadata for bounded streaming…")
        while True:
            if cancel_check and cancel_check():
                raise TorrentCancelled("Torrent loading cancelled")
            if time.monotonic() >= deadline:
                raise RuntimeError("Torrent metadata lookup timed out")
            try:
                line = messages.get(timeout=0.1)
            except queue.Empty:
                continue
            if line is None:
                raise RuntimeError("Torrent stream helper stopped before becoming ready")
            message = json.loads(line)
            if "error" in message:
                raise RuntimeError(message["error"])
            if "progress" in message:
                if progress_callback:
                    progress_callback(message['progress'])
                continue
            if "ready" in message:
                _log.debug(
                    "Bounded torrent stream ready: rewind_seconds=%d rewind_mb=%d ahead_mb=%d",
                    config.rewind_seconds,
                    config.rewind_mb,
                    config.ahead_mb,
                )
                return PreparedTorrentStream(message["ready"], runtime)
    except BaseException:
        runtime.close()
        raise
