"""Read a magnet's video inventory in upload-only mode, without payload requests."""
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
import time
import json
import subprocess
import sys
import atexit
from threading import Lock

from .runtime import import_libtorrent, _wait_for_metadata, VIDEO_EXTS

METADATA_TIMEOUT = 60
HELPER_TIMEOUT_GRACE = 5
# Allow process cleanup and catalog result publication after peer discovery.
CATALOG_TIMEOUT = METADATA_TIMEOUT + HELPER_TIMEOUT_GRACE + 5

_helpers = set()
_helpers_lock = Lock()


def _stop_helpers():
    with _helpers_lock:
        for process in tuple(_helpers):
            if process.poll() is None:
                process.kill()


atexit.register(_stop_helpers)


def video_inventory(info):
    files = info.files()
    result = []
    for index in range(files.num_files()):
        path = str(files.file_path(index))
        relative = PurePosixPath(path.replace('\\', '/'))
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('Torrent contains an unsafe file path')
        if relative.suffix.lower() in VIDEO_EXTS and int(files.file_size(index)) > 0:
            result.append({'index': index, 'path': path, 'size': int(files.file_size(index))})
    if not result:
        raise RuntimeError('No video files found in this torrent')
    return tuple(result)


def fetch_video_inventory(magnet, *, lt_module=None, timeout=METADATA_TIMEOUT, cancel_check=None):
    if lt_module is None:
        return _isolated_inventory(magnet, timeout=timeout, cancel_check=cancel_check)
    return _native_inventory(magnet, lt_module=lt_module, timeout=timeout, cancel_check=cancel_check)


def _isolated_inventory(magnet, *, timeout, cancel_check):
    """Native bindings may hold the GIL during session work and teardown."""
    from .runtime import TorrentCancelled
    if cancel_check and cancel_check():
        raise TorrentCancelled('Torrent metadata lookup cancelled')
    process = subprocess.Popen(
        [sys.executable, '-m', 'media_cli.torrents.metadata_worker'],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    with _helpers_lock:
        _helpers.add(process)
    deadline = time.monotonic() + timeout + HELPER_TIMEOUT_GRACE
    payload = json.dumps({'magnet': magnet, 'timeout': timeout})
    try:
        while True:
            if cancel_check and cancel_check():
                raise TorrentCancelled('Torrent metadata lookup cancelled')
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('Torrent metadata lookup timed out')
            try:
                output, _stderr = process.communicate(input=payload, timeout=min(.1, remaining))
                break
            except subprocess.TimeoutExpired:
                payload = None
        try:
            result = json.loads(output)
        except (ValueError, TypeError) as error:
            raise RuntimeError('Torrent metadata helper failed to return its file list') from error
        if not isinstance(result, dict):
            raise RuntimeError('Torrent metadata helper returned an invalid response')
        if process.returncode or 'error' in result:
            raise RuntimeError(result.get('error') or 'Torrent metadata helper failed')
        return tuple(result['files'])
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate()
        with _helpers_lock:
            _helpers.discard(process)


def _native_inventory(magnet, *, lt_module=None, timeout=METADATA_TIMEOUT, cancel_check=None):
    lt = lt_module or import_libtorrent()
    # Fail closed on bindings too old to prevent payload requests during preview.
    upload_mode = getattr(lt.torrent_flags, 'upload_mode', None)
    if upload_mode is None:
        raise RuntimeError('Update libtorrent: metadata preview requires upload-only mode')
    session = lt.session({'enable_dht': True, 'enable_lsd': True,
                          'enable_upnp': False, 'enable_natpmp': False})
    handle = None
    with TemporaryDirectory(prefix='anyplay-torrent-metadata-') as directory:
        try:
            params = lt.parse_magnet_uri(magnet)
            params.save_path = str(Path(directory))
            params.flags |= upload_mode
            # Auto-managed queues must not clear upload mode behind our back.
            auto = getattr(lt.torrent_flags, 'auto_managed', 0)
            paused = getattr(lt.torrent_flags, 'paused', 0)
            params.flags &= ~(auto | paused)
            handle = session.add_torrent(params)
            _wait_for_metadata(handle, timeout=timeout, sleep=time.sleep,
                               cancel_check=cancel_check, poll_seconds=.2)
            return video_inventory(handle.torrent_file())
        finally:
            if handle is not None:
                handle.pause()
                session.remove_torrent(handle)
