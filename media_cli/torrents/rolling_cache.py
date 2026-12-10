"""Bounded verified-piece storage and a seekable local torrent stream.

Exported pieces outlive a small native download workspace. Native workspaces
are closed before removal; libtorrent never advertises deleted storage.
"""

import logging
import re
import secrets
import select
import shutil
import socket
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath

MIB = 1024**2


class PieceCache:
    def __init__(self, directory, size, *, seconds=600, behind=1024 * MIB, ahead=128 * MIB):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.size, self.seconds, self.behind, self.ahead = size, seconds, behind, ahead
        self.entries = OrderedDict()
        self.position, self.duration, self.cursor = 0.0, 0.0, 0
        self.lock = threading.RLock()
        self.on_evict = None

    def advance(self, position, duration):
        with self.lock:
            self.position, self.duration = max(0.0, position), max(0.0, duration)
            if self.duration:
                self.cursor = min(self.size, int(self.size * self.position / self.duration))
            self.trim()

    def get(self, piece):
        with self.lock:
            entry = self.entries.get(piece)
            if entry is None:
                return None
            self.entries.move_to_end(piece)
            return (self.directory / str(piece)).read_bytes()

    def put(self, piece, offset, data):
        with self.lock:
            if not self.duration:
                self.cursor = offset
            path = self.directory / str(piece)
            temporary = path.with_suffix(".partial")
            temporary.write_bytes(data)
            temporary.replace(path)
            self.entries[piece] = (offset, len(data), self.position)
            self.trim()

    def trim(self):
        evicted = []

        def remove(piece, *, native=True):
            self.entries.pop(piece)
            (self.directory / str(piece)).unlink(missing_ok=True)
            if native:
                evicted.append(piece)

        # Time-to-byte mapping is an estimate for variable-bitrate media. The
        # byte limits below remain strict regardless of that estimate.
        cutoff = int(self.size * max(0.0, self.position - self.seconds) / self.duration) if self.duration else None
        for piece, (offset, length, seen) in tuple(self.entries.items()):
            if offset + length <= self.cursor and (
                (cutoff is not None and offset + length <= cutoff)
                or (cutoff is None and seen < self.position - self.seconds)
            ):
                remove(piece)
        for behind, limit in ((True, self.behind), (False, self.ahead)):
            candidates = [
                (key, value) for key, value in self.entries.items() if (value[0] + value[1] <= self.cursor) == behind
            ]
            total = sum(value[1] for _, value in candidates)
            # Evict oldest bytes behind playback; farthest bytes ahead first.
            candidates.sort(key=lambda item: item[1][0], reverse=not behind)
            for key, value in candidates:
                if total <= limit:
                    break
                remove(key, native=behind)
                total -= value[1]
        if evicted and self.on_evict is not None:
            self.on_evict(evicted)


class NativePieces:
    def __init__(self, stream, root, config, *, lt_module=None):
        from .metadata import video_inventory
        from .runtime import _wait_for_metadata, import_libtorrent

        self.lt = lt_module or import_libtorrent()
        self.stream, self.root, self.config = stream, Path(root), config
        self.directory = self.root / "native"
        self.info = None
        self.session = self.handle = None
        self.written = set()
        self.workspace_bytes = 128 * MIB
        self.peers = set()
        self.lock = threading.RLock()
        self.changed = threading.Condition(self.lock)
        self.pending = {}
        self.buffers = {}
        self.read_requests = set()
        self.retire = False
        self.open()
        _wait_for_metadata(self.handle, timeout=config.metadata_timeout, sleep=time.sleep, poll_seconds=0.2)
        self.info = self.handle.torrent_file()
        files = self.info.files()
        for index in range(files.num_files()):
            path = PurePosixPath(str(files.file_path(index)).replace("\\", "/"))
            if path.is_absolute() or ".." in path.parts:
                raise ValueError("Torrent contains an unsafe file path")
        videos = video_inventory(self.info)
        requested = (stream.get("torrent") or {}).get("file_index")
        if requested is not None and type(requested) is not int:
            raise ValueError("Selected torrent file index is invalid")
        selected = (
            next((file for file in videos if file["index"] == requested), None)
            if requested is not None
            else max(videos, key=lambda file: file["size"])
        )
        if selected is None:
            raise ValueError("Selected torrent file index is invalid")
        expected = (stream.get("torrent") or {}).get("file_path")
        if expected and expected != selected["path"]:
            raise ValueError("Torrent file metadata changed; reload its video list")
        self.path, self.size = selected["path"], selected["size"]
        self.file_offset = int(files.file_offset(selected["index"]))
        self.piece_length = int(self.info.piece_length())
        self.last_piece = (self.file_offset + self.size - 1) // self.piece_length
        if self.piece_length > 64 * MIB:
            raise ValueError("Torrent pieces exceed the bounded streaming workspace")
        self.handle.prioritize_files([0] * files.num_files())
        self.handle.prioritize_pieces([0] * self.info.num_pieces())
        self.handle.unset_flags(self.lt.torrent_flags.upload_mode)

    def open(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        lt = self.lt
        self.session = lt.session(
            {
                "enable_dht": True,
                "enable_lsd": True,
                "alert_mask": 9,
                "listen_interfaces": "0.0.0.0:0",
                "close_redundant_connections": False,
                "enable_upnp": False,
                "enable_natpmp": False,
            }
        )
        params = lt.parse_magnet_uri(self.stream.get("link") or self.stream.get("sourceUrl"))
        self.peers.update(params.peers)
        params.peers = list(self.peers)
        params.save_path = str(self.directory)
        params.flags |= lt.torrent_flags.default_dont_download
        params.flags &= ~(lt.torrent_flags.auto_managed | lt.torrent_flags.paused)
        if self.info is None:
            params.flags |= lt.torrent_flags.upload_mode
        else:
            params.ti = self.info
            params.file_priorities = [0] * self.info.files().num_files()
            params.piece_priorities = [0] * self.info.num_pieces()
        self.handle = self.session.add_torrent(params)

    def close_native(self):
        if self.handle is not None:
            self.handle.pause()
        # Dropping the owning session waits for its disk work in this helper
        # process, before the workspace can be removed or reused.
        self.handle = None
        self.session = None

    def expire(self, pieces):
        # Reclaim any duplicate native copies of evicted exported data too.
        # Retire the complete native session instead of invalidating live bytes.
        with self.lock:
            if self.written.intersection(pieces):
                self.retire = True
                if not self.pending:
                    self.rotate()

    def rotate(self):
        self.close_native()
        shutil.rmtree(self.directory)
        self.written.clear()
        self.buffers.clear()
        self.read_requests.clear()
        self.retire = False
        self.open()

    def allocated(self):
        return sum(
            getattr(stat, "st_blocks", (stat.st_size + 511) // 512) * 512
            for path in self.directory.rglob("*")
            if path.is_file()
            for stat in (path.stat(),)
        )

    def schedule(self):
        missing = [piece for piece in self.pending if not self.handle.have_piece(piece)]
        if not missing:
            return
        priorities = [0] * self.info.num_pieces()
        available = max(0, (self.workspace_bytes - self.allocated()) // self.piece_length - len(missing))
        anchor = min(missing)
        count = max(1, min(64 * MIB, self.workspace_bytes // 2) // self.piece_length)
        for piece in range(anchor, min(self.last_piece + 1, anchor + count)):
            if available and piece not in self.pending and not self.handle.have_piece(piece):
                priorities[piece] = 1
                available -= 1
        # A tail/cue probe must not remove the active video reader's priorities.
        for piece in self.pending:
            priorities[piece] = 7
        self.handle.prioritize_pieces(priorities)
        for piece in missing:
            self.handle.set_piece_deadline(piece, 0)
        if not self.handle.get_peer_info():
            for peer in self.peers:
                self.handle.connect_peer(peer)

    def drain_reads(self):
        for alert in self.session.pop_alerts():
            piece = getattr(alert, "piece", None)
            if piece in self.pending and hasattr(alert, "buffer"):
                error = getattr(alert, "error", None)
                self.buffers[piece] = (
                    RuntimeError(error.message()) if error is not None and error.value() else bytes(alert.buffer)
                )
                self.changed.notify_all()

    def read(self, piece, cancelled):
        deadline = time.monotonic() + 60
        reported = 0.0
        with self.changed:
            while True:
                if cancelled():
                    raise InterruptedError("Stream request retired")
                if time.monotonic() >= deadline:
                    raise TimeoutError("Timed out waiting for torrent workspace")
                reserved = sum(not self.handle.have_piece(index) for index in self.pending)
                if piece not in self.pending:
                    reserved += 1
                full = (
                    not self.handle.have_piece(piece)
                    and self.allocated() + reserved * self.piece_length > self.workspace_bytes
                )
                if full or (self.retire and not self.pending):
                    if self.pending:
                        self.changed.wait(0.05)
                        continue
                    self.rotate()
                break
            if shutil.disk_usage(self.root).free < self.piece_length * 2 + 64 * MIB:
                raise RuntimeError("Not enough free space for torrent streaming")
            self.pending[piece] = self.pending.get(piece, 0) + 1
            try:
                self.schedule()
            except BaseException:
                self.pending[piece] -= 1
                if not self.pending[piece]:
                    del self.pending[piece]
                self.changed.notify_all()
                raise
        try:
            while True:
                with self.changed:
                    for peer in self.handle.get_peer_info():
                        if len(self.peers) < 64:
                            self.peers.add(peer.ip)
                    if cancelled():
                        raise InterruptedError("Stream request retired")
                    now = time.monotonic()
                    if now >= deadline:
                        raise TimeoutError(f"Timed out waiting for torrent piece {piece}")
                    status = self.handle.status()
                    error = getattr(status, "errc", None)
                    if error is not None and error.value():
                        raise RuntimeError(error.message())
                    if not self.handle.have_piece(piece) and now - reported >= 5:
                        reported = now
                        logging.getLogger(__name__).debug(
                            "Torrent piece waiting: piece=%d peers=%d rate=%d pending=%d",
                            piece,
                            getattr(status, "num_peers", 0),
                            getattr(status, "download_rate", 0),
                            len(self.pending),
                        )
                    if self.handle.have_piece(piece) and piece not in self.read_requests:
                        self.read_requests.add(piece)
                        self.handle.read_piece(piece)
                    self.drain_reads()
                    raw = self.buffers.get(piece)
                    if isinstance(raw, Exception):
                        raise raw
                    if raw is not None:
                        start = max(0, piece * self.piece_length - self.file_offset)
                        end = min(self.size, (piece + 1) * self.piece_length - self.file_offset)
                        skip = self.file_offset + start - piece * self.piece_length
                        data = raw[skip : skip + end - start]
                        if len(data) != end - start:
                            raise RuntimeError("Verified torrent piece is not readable yet")
                        self.written.add(piece)
                        return start, data
                    # Release the scheduler lock while peers deliver data, so
                    # other ranges and playback-position updates can proceed.
                    self.changed.wait(0.05)
        finally:
            with self.changed:
                self.pending[piece] -= 1
                if not self.pending[piece]:
                    del self.pending[piece]
                    self.buffers.pop(piece, None)
                    self.read_requests.discard(piece)
                    self.handle.reset_piece_deadline(piece)
                if self.pending:
                    self.schedule()
                elif self.retire:
                    self.rotate()
                self.changed.notify_all()


def warm_cache(source, cache, config, progress):
    """Buffer the video head and container tail before announcing readiness."""
    head = min(source.size, max(1, config.buffer_mb) * MIB)
    tail = max(head, source.size - max(8, config.tail_buffer_mb) * MIB)
    spans = [(0, head)] + ([(tail, source.size)] if tail < source.size else [])
    total = sum(end - start for start, end in spans)
    ready, updated = [0], [0.0]
    report_lock = threading.Lock()

    def report(count):
        with report_lock:
            ready[0] += count
            now = time.monotonic()
            if ready[0] == total or now - updated[0] >= 0.25:
                updated[0] = now
                progress(f"Torrent: buffering startup data {ready[0] / MIB:.1f}/{total / MIB:.1f} MiB")

    def fill(span):
        start, end = span
        first = (source.file_offset + start) // source.piece_length
        last = (source.file_offset + end - 1) // source.piece_length
        for piece in range(first, last + 1):
            offset = max(0, piece * source.piece_length - source.file_offset)
            data = cache.get(piece)
            if data is None:
                offset, data = source.read(piece, lambda: False)
                cache.put(piece, offset, data)
            report(max(0, min(end, offset + len(data)) - max(start, offset)))

    report(0)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(fill, spans))
    cache.cursor = 0


def start_server(source, cache, stopped):
    token = secrets.token_urlsafe(24)
    route = "/" + token + "/video" + Path(source.path).suffix

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_HEAD(self):
            self.serve(head=True)

        def do_GET(self):
            self.serve()

        def serve(self, head=False):
            if self.path != route:
                self.send_error(404)
                return
            start, end = 0, source.size - 1
            requested = self.headers.get("Range")
            if requested:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", requested)
                if not match or not any(match.groups()):
                    self.send_error(416)
                    return
                first, last = match.groups()
                if first:
                    start, end = int(first), min(end, int(last)) if last else end
                else:
                    start = max(0, source.size - int(last))
                if start > end or start >= source.size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{source.size}")
                    self.end_headers()
                    return
            self.send_response(206 if requested else 200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if requested:
                self.send_header("Content-Range", f"bytes {start}-{end}/{source.size}")
            self.end_headers()
            if head:
                return
            logger = logging.getLogger(__name__)
            logger.debug("Torrent range opened: start=%d end=%d", start, end)

            def cancelled():
                if stopped.is_set():
                    return True
                # Players may probe cues/audio in a second HTTP request while
                # the first is still reading video. Only retire this client's
                # abandoned connection, never another client's valid range.
                try:
                    readable = select.select([self.connection], [], [], 0)[0]
                    return bool(readable) and not self.connection.recv(1, socket.MSG_PEEK)
                except OSError:
                    return True

            try:
                cursor = start
                while cursor <= end and not cancelled():
                    piece = (source.file_offset + cursor) // source.piece_length
                    offset = max(0, piece * source.piece_length - source.file_offset)
                    data = cache.get(piece)
                    if data is None:
                        offset, data = source.read(piece, cancelled)
                        cache.put(piece, offset, data)
                    first = cursor - offset
                    chunk = data[first : first + min(len(data) - first, end - cursor + 1)]
                    if not chunk:
                        raise RuntimeError("Empty torrent stream piece")
                    self.wfile.write(chunk)
                    cursor += len(chunk)
            except (OSError, RuntimeError) as error:
                if not isinstance(error, (BrokenPipeError, ConnectionResetError, InterruptedError)):
                    logging.getLogger(__name__).warning("Torrent range request failed: %s", error)
                self.close_connection = True
            else:
                logger.debug(
                    "Torrent range %s: start=%d next=%d end=%d",
                    "completed" if cursor > end else "client-closed",
                    start,
                    cursor,
                    end,
                )

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}{route}"
