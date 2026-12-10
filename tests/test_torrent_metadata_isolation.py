"""Metadata helpers stay cancellable without loading native bindings in the UI."""
import json
import subprocess
import sys

import pytest

from media_cli.torrents import metadata
from media_cli.torrents.runtime import TorrentCancelled


def helper(monkeypatch, script):
    real_popen = subprocess.Popen
    children = []

    def start(command, **kwargs):
        assert command == [sys.executable, '-m', 'media_cli.torrents.metadata_worker']
        child = real_popen([sys.executable, '-c', script], **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(metadata.subprocess, 'Popen', start)
    return children


def test_metadata_helper_receives_private_input_and_returns_original_indexes(monkeypatch):
    children = helper(monkeypatch, '''
import json,sys,time
request=json.load(sys.stdin)
assert request['magnet']=='magnet:test' and request['timeout']==10
time.sleep(.15)
print(json.dumps({'files':[{'index':3,'path':'Batch/E02.mkv','size':200}]}))
''')
    assert metadata.fetch_video_inventory('magnet:test', timeout=10) == (
        {'index': 3, 'path': 'Batch/E02.mkv', 'size': 200},)
    assert children[0].poll() == 0
    assert not metadata._helpers


def test_metadata_helper_cancel_kills_and_reaps_child(monkeypatch):
    children = helper(monkeypatch, 'import time;time.sleep(30)')
    checks = iter([False, True])
    with pytest.raises(TorrentCancelled):
        metadata.fetch_video_inventory('magnet:test', cancel_check=lambda: next(checks))
    assert children[0].poll() is not None
    assert not metadata._helpers


def test_metadata_helper_timeout_kills_and_reaps_child(monkeypatch):
    children = helper(monkeypatch, 'import time;time.sleep(30)')
    ticks = iter([0, 10])
    monkeypatch.setattr(metadata.time, 'monotonic', lambda: next(ticks))
    with pytest.raises(TimeoutError):
        metadata.fetch_video_inventory('magnet:test', timeout=1)
    assert children[0].poll() is not None
    assert not metadata._helpers


def test_metadata_helper_error_reaches_caller(monkeypatch):
    helper(monkeypatch, 'import json;print(json.dumps({"error":"no video files"}));raise SystemExit(1)')
    with pytest.raises(RuntimeError, match='no video files'):
        metadata.fetch_video_inventory('magnet:test')


def test_worker_protocol_is_not_polluted_by_terminal_exit_hooks():
    child = subprocess.run([sys.executable, '-m', 'media_cli.torrents.metadata_worker'],
                           input='{}', text=True, capture_output=True, timeout=5)
    assert child.returncode == 1
    assert 'error' in json.loads(child.stdout)
    assert '\x1b' not in child.stdout
