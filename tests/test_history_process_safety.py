"""Real CLI/service processes must not overwrite independent History changes."""
import json
import os
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX process locking")

WORKER = r'''
import json, sys, time
from pathlib import Path
from media_cli.core import storage
from media_cli.state import paths
root, role = Path(sys.argv[1]), sys.argv[2]
paths.STATE_DIR = str(root)
paths.HISTORY_PATH = str(root / 'history.json')
storage.is_incognito = lambda: False
storage.load_config = lambda: {'auto_merge_history': False}
storage.load_history()  # Deliberately retain an old snapshot in both processes.
(root / (role + '.ready')).touch()
while not (root / 'go').exists():
    time.sleep(.005)
if role == 'refresh':
    original = storage._atomic_write_json
    def paused_write(*args, **kwargs):
        (root / 'refresh.writing').touch()
        while not (root / 'release').exists():
            time.sleep(.005)
        return original(*args, **kwargs)
    storage._atomic_write_json = paused_write
    storage.patch_history_entry_state(dict(show=dict(_id='one', _provider='example', name='Updated'),
                                          translation_type='sub', episode='0'))
else:
    while not (root / 'refresh.writing').exists():
        time.sleep(.005)
    (root / 'progress.entering').touch()
    storage._write_history_progress(dict(_id='one', _provider='example'), 7, 'sub', '7', None, False)
'''


def wait_file(path, processes):
    import time
    until = time.monotonic() + 5
    while time.monotonic() < until:
        if path.exists():
            return
        assert all(p.poll() is None for p in processes), 'Worker exited prematurely'
        time.sleep(.005)
    pytest.fail(f'Timed out waiting for {path.name}')


def test_refresh_and_progress_processes_preserve_both_updates(tmp_path):
    history = tmp_path / 'history.json'
    history.write_text(json.dumps([dict(show=dict(_id='one', _provider='example', name='Original'),
                                       translation_type='sub', episode='1', progress=1)]))
    processes = []
    try:
        refresh = subprocess.Popen([sys.executable, '-c', WORKER, str(tmp_path), 'refresh'],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        processes.append(refresh)
        progress = subprocess.Popen([sys.executable, '-c', WORKER, str(tmp_path), 'progress'],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        processes.append(progress)
        for role in ('refresh', 'progress'):
            wait_file(tmp_path / f'{role}.ready', processes)
        # Start refresh first and hold it after reading, immediately before save.
        (tmp_path / 'go').touch()
        wait_file(tmp_path / 'refresh.writing', processes)
        wait_file(tmp_path / 'progress.entering', processes)
        # Allow the second process time to attempt its transaction while locked.
        try:
            progress.wait(timeout=.15)
        except subprocess.TimeoutExpired:
            pass
        (tmp_path / 'release').touch()
        for process in processes:
            out, err = process.communicate(timeout=5)
            assert process.returncode == 0, (out, err)
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.communicate()
    result = json.loads(history.read_text())[0]
    assert result['episode'] == '7'
    assert result['show']['name'] == 'Updated'


def test_cached_refresh_cannot_restore_entry_deleted_by_another_process(monkeypatch, tmp_path):
    from media_cli.core import storage

    monkeypatch.setattr(storage.paths, 'HISTORY_PATH', str(tmp_path / 'history.json'))
    monkeypatch.setattr(storage.paths, 'STATE_DIR', str(tmp_path))
    monkeypatch.setattr(storage, 'is_incognito', lambda: False)
    initial = dict(show=dict(_id='one', _provider='example', name='Original'),
                   translation_type='sub', episode='1')
    storage.save_refreshed_history([initial])
    stale = storage.load_history()[0]
    stale['show']['name'] = 'Late refresh'
    child = r'''
import sys
from media_cli.core import storage
from media_cli.state import paths
paths.HISTORY_PATH = sys.argv[1]
storage.is_incognito = lambda: False
assert storage.delete_history_entry('one', 'sub', provider_id='example')
'''
    subprocess.run([sys.executable, '-c', child, storage.paths.HISTORY_PATH],
                   check=True, capture_output=True, timeout=5)
    assert storage.patch_history_entry_state(stale) is False
    assert json.loads((tmp_path / 'history.json').read_text()) == []


def test_history_write_syncs_file_then_rename_then_directory(monkeypatch, tmp_path):
    import stat
    from media_cli.state import io

    events = []
    original_sync, original_replace = os.fsync, os.replace

    def sync(fd):
        events.append('directory' if stat.S_ISDIR(os.fstat(fd).st_mode) else 'file')
        return original_sync(fd)

    def replace(source, target):
        events.append('rename')
        return original_replace(source, target)

    monkeypatch.setattr(os, 'fsync', sync)
    monkeypatch.setattr(os, 'replace', replace)
    assert io.atomic_write_json(str(tmp_path / 'history.json'), [], sync_directory=True)
    assert events == ['file', 'rename', 'directory']
