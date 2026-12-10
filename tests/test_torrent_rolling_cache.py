import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from media_cli.torrents.rolling_cache import PieceCache, start_server


def test_rewind_expires_when_time_or_size_is_exceeded(tmp_path):
    cache = PieceCache(tmp_path, 2000, seconds=10, behind=200, ahead=200)
    cache.advance(100, 200)
    for i in range(8, 12):
        cache.put(i, i * 100, bytes([i]) * 100)
    assert set(cache.entries) == {9, 10, 11}
    cache.advance(120, 200)
    assert 8 not in cache.entries and 9 not in cache.entries
    assert sum(v[1] for v in cache.entries.values()) <= 400
    cache.put(12, 1200, b"x" * 100)
    cache.put(13, 1300, b"x" * 100)
    cache.advance(140, 200)
    assert sum(v[1] for v in cache.entries.values() if v[0] + v[1] <= cache.cursor) <= 200


def test_paused_time_does_not_age_cache_and_disk_files_are_reclaimed(tmp_path):
    cache = PieceCache(tmp_path, 1000, seconds=10, behind=100, ahead=100)
    cache.advance(50, 100)
    cache.put(4, 400, b"x" * 100)
    cache.advance(50, 100)
    assert cache.get(4) == b"x" * 100
    cache.advance(80, 100)
    assert cache.get(4) is None
    assert not (tmp_path / "4").exists()


def test_size_limit_evicts_before_time_limit_and_notifies_native_cache(tmp_path):
    cache = PieceCache(tmp_path, 10000, seconds=600, behind=250, ahead=100)
    evicted = []
    cache.on_evict = evicted.extend
    cache.advance(50, 100)
    for piece in range(40, 50):
        cache.put(piece, piece * 100, b"x" * 100)
    assert set(cache.entries) == {48, 49}
    assert evicted == list(range(40, 48))
    assert sum(path.stat().st_size for path in tmp_path.iterdir()) == 200


def test_range_proxy_refetches_evicted_data_and_preserves_bytes(tmp_path):
    payload = bytes(range(200)) * 4

    class Source:
        size, path, file_offset, piece_length = len(payload), "video.mkv", 0, 100
        calls = []

        def read(self, piece, cancelled):
            assert not cancelled()
            self.calls.append(piece)
            return piece * 100, payload[piece * 100 : (piece + 1) * 100]

    source = Source()
    cache = PieceCache(tmp_path, source.size, seconds=10, behind=100, ahead=100)
    stopped = threading.Event()
    server, url = start_server(source, cache, stopped)
    try:
        for start in (0, 400, 0):
            cache.advance(start, 800)
            with urlopen(Request(url, headers={"Range": f"bytes={start}-{start + 99}"})) as response:
                assert response.status == 206
                assert response.read() == payload[start : start + 100]
        assert source.calls == [0, 4, 0]
        with urlopen(Request(url, method="HEAD")) as response:
            assert int(response.headers["Content-Length"]) == len(payload)
            assert response.read() == b""
        with urlopen(Request(url, headers={"Range": "bytes=-20"})) as response:
            assert response.read() == payload[-20:]
        for headers in ({"Range": "bytes=9999-"}, {"Range": "bytes=0-10,20-30"}):
            with pytest.raises(HTTPError) as error:
                urlopen(Request(url, headers=headers))
            assert error.value.code == 416
        with pytest.raises(HTTPError) as error:
            urlopen(url + "/wrong-token")
        assert error.value.code == 404
    finally:
        stopped.set()
        server.shutdown()
        server.server_close()


def test_cache_does_not_accumulate_ahead_without_known_duration(tmp_path):
    cache = PieceCache(tmp_path, 10000, behind=100, ahead=100)
    for piece in range(50):
        cache.put(piece, piece * 100, b"x" * 100)
    assert sum(value[1] for value in cache.entries.values()) <= 200
    assert sum(path.stat().st_size for path in Path(tmp_path).iterdir()) <= 200


def test_abandoned_cleanup_preserves_live_and_unmarked_directories(tmp_path, monkeypatch):
    from media_cli.torrents.rolling_stream import _clean_abandoned

    current, dead, live, old = [tmp_path / name for name in ("stream-now", "stream-dead", "stream-live", "stream-old")]
    for path in (current, dead, live, old):
        path.mkdir()
    (dead / "owner.pid").write_text("100")
    (live / "owner.pid").write_text("200")

    def alive(pid, signal):
        if pid == 100:
            raise ProcessLookupError()

    monkeypatch.setattr("media_cli.torrents.rolling_stream.os.kill", alive)
    _clean_abandoned(current)
    assert not dead.exists()
    assert current.exists() and live.exists() and old.exists()


def test_production_preparation_uses_bounded_backend(monkeypatch):
    from unittest.mock import Mock

    from media_cli.torrents.runtime import TorrentRuntimeConfig, prepare_torrent_stream

    prepare = Mock(return_value="bounded")
    monkeypatch.setattr("media_cli.torrents.rolling_stream.prepare_rolling_stream", prepare)
    stream = {"type": "torrent", "link": "magnet:?xt=urn:btih:" + "a" * 40}
    assert prepare_torrent_stream(stream) == "bounded"
    assert prepare.call_args.args[1] == TorrentRuntimeConfig()


def test_overlapping_range_requests_do_not_cancel_each_other(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    payload = b"a" * 100 + b"b" * 100
    first_started, release_first = threading.Event(), threading.Event()

    class Source:
        size, path, file_offset, piece_length = len(payload), "video.mkv", 0, 100

        def read(self, piece, cancelled):
            if piece == 0:
                first_started.set()
                assert release_first.wait(3)
            if cancelled():
                raise InterruptedError("Existing request was cancelled by another range")
            return piece * 100, payload[piece * 100 : (piece + 1) * 100]

    stopped = threading.Event()
    cache = PieceCache(tmp_path, len(payload), behind=100, ahead=200)
    server, url = start_server(Source(), cache, stopped)

    def fetch(start):
        with urlopen(Request(url, headers={"Range": f"bytes={start}-{start + 99}"}), timeout=4) as response:
            return response.read()

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(fetch, 0)
            try:
                assert first_started.wait(3)
                second = pool.submit(fetch, 100)
                assert second.result(timeout=3) == payload[100:]
            finally:
                release_first.set()
            assert first.result(timeout=3) == payload[:100]
    finally:
        stopped.set()
        release_first.set()
        server.shutdown()
        server.server_close()


def test_only_disconnected_clients_cancel_their_pending_reads(tmp_path):
    import socket
    import time
    from urllib.parse import urlsplit

    started, disconnected = threading.Event(), threading.Event()

    class Source:
        size, path, file_offset, piece_length = 100, "video.mkv", 0, 100

        def read(self, piece, cancelled):
            started.set()
            deadline = time.monotonic() + 3
            while not cancelled() and time.monotonic() < deadline:
                time.sleep(0.01)
            if cancelled():
                disconnected.set()
            raise InterruptedError("Read retired")

    stopped = threading.Event()
    server, url = start_server(Source(), PieceCache(tmp_path, 100), stopped)
    client = socket.create_connection(("127.0.0.1", server.server_port), timeout=3)
    try:
        path = urlsplit(url).path
        client.sendall(f"GET {path} HTTP/1.1\r\nHost: localhost\r\nRange: bytes=0-99\r\n\r\n".encode())
        assert started.wait(2)
        client.close()
        assert disconnected.wait(2)
    finally:
        client.close()
        stopped.set()
        server.shutdown()
        server.server_close()


def test_missing_tail_does_not_hold_up_ready_head_data(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    from media_cli.torrents.rolling_cache import NativePieces

    tail_started, cancel = threading.Event(), threading.Event()

    class Handle:
        pieces = {0}
        alerts = []

        def have_piece(self, piece):
            return piece in self.pieces

        def get_peer_info(self):
            return []

        def prioritize_pieces(self, values):
            if values[9] == 7:
                tail_started.set()

        def set_piece_deadline(self, *_args):
            pass

        def reset_piece_deadline(self, *_args):
            pass

        def status(self):
            return SimpleNamespace(errc=None)

        def read_piece(self, piece):
            self.alerts.append(SimpleNamespace(piece=piece, buffer=bytes([65 + piece]) * 4, error=None))

    handle = Handle()

    def alerts():
        result, handle.alerts = handle.alerts, []
        return result

    source = NativePieces.__new__(NativePieces)
    source.handle, source.session = handle, SimpleNamespace(pop_alerts=alerts)
    source.lock = threading.RLock()
    source.changed = threading.Condition(source.lock)
    source.pending, source.buffers, source.read_requests, source.written = {}, {}, set(), set()
    source.peers, source.retire = set(), False
    source.root, source.piece_length, source.file_offset, source.size = tmp_path, 4, 0, 40
    source.workspace_bytes, source.last_piece = 128 * 1024**2, 9
    source.info = SimpleNamespace(num_pieces=lambda: 10)
    source.allocated = lambda: 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        tail = pool.submit(source.read, 9, cancel.is_set)
        try:
            assert tail_started.wait(2)
            head = pool.submit(source.read, 0, cancel.is_set)
            assert head.result(timeout=2) == (0, b"AAAA")
            with source.changed:
                handle.pieces.add(9)
                source.changed.notify_all()
            assert tail.result(timeout=2) == (36, b"JJJJ")
        finally:
            cancel.set()


def test_startup_warms_both_head_and_tail_before_ready(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from media_cli.torrents import rolling_cache

    monkeypatch.setattr(rolling_cache, "MIB", 16)

    class Source:
        file_offset, size, piece_length = 0, 12 * 16, 16
        calls = []

        def read(self, piece, cancelled):
            self.calls.append(piece)
            return piece * 16, bytes([piece]) * 16

    source = Source()
    cache = PieceCache(tmp_path, source.size)
    progress = []
    rolling_cache.warm_cache(source, cache, SimpleNamespace(buffer_mb=2, tail_buffer_mb=0), progress.append)
    expected = {0, 1, *range(4, 12)}
    assert set(source.calls) == set(cache.entries) == expected
    assert progress[-1].endswith("10.0/10.0 MiB")
    assert cache.cursor == 0


def test_startup_progress_is_reported_before_prepared_stream_returns(tmp_path, monkeypatch):
    import subprocess
    import sys

    from media_cli.torrents import rolling_stream
    from media_cli.torrents.runtime import TorrentRuntimeConfig

    real_popen = subprocess.Popen
    script = """
import sys,json
json.loads(sys.stdin.readline())
print(json.dumps({'progress':'Torrent: buffering startup data 64/72 MiB'}),flush=True)
print(json.dumps({'ready':'http://127.0.0.1:1234/ready'}),flush=True)
for line in sys.stdin:
    if json.loads(line).get('stop'):break
"""

    def spawn(command, **kwargs):
        assert command[-1] == "media_cli.torrents.rolling_worker"
        return real_popen([sys.executable, "-c", script], **kwargs)

    monkeypatch.setattr(rolling_stream.subprocess, "Popen", spawn)
    progress = []
    prepared = rolling_stream.prepare_rolling_stream(
        {}, TorrentRuntimeConfig(cache_root=tmp_path), progress_callback=progress.append
    )
    try:
        assert progress[-1] == "Torrent: buffering startup data 64/72 MiB"
        assert prepared.path == "http://127.0.0.1:1234/ready"
    finally:
        prepared.close()
