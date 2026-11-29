"""Image conversion tools belong to CLI lifetime, not daemon worker lifetime."""
import sys
import threading

import pytest

from media_cli.ui import image_process


@pytest.fixture(autouse=True)
def isolated_image_tools(monkeypatch):
    monkeypatch.setattr(image_process, '_closing', False)
    monkeypatch.setattr(image_process, '_processes', set())
    yield
    image_process.shutdown()


def test_image_tool_output_and_nonzero_exit_are_captured():
    result = image_process.run([sys.executable, '-c', "print('IMAGE')"], text=True, timeout=2, check=True)
    assert result.stdout == 'IMAGE\n'
    assert not image_process._processes
    with pytest.raises(image_process.subprocess.CalledProcessError):
        image_process.run([sys.executable, '-c', 'raise SystemExit(2)'], timeout=2, check=True)
    assert not image_process._processes


def test_timeout_reaps_process_and_releases_registry():
    with pytest.raises(image_process.subprocess.TimeoutExpired):
        image_process.run([sys.executable, '-c', 'import time; time.sleep(30)'], timeout=.1)
    assert not image_process._processes


def test_shutdown_reaps_active_image_tool_and_rejects_late_start(monkeypatch):
    entered = threading.Event()
    real_popen = image_process.subprocess.Popen
    children = []
    def launch(*args, **kwargs):
        process = real_popen(*args, **kwargs)
        children.append(process)
        entered.set()
        return process
    monkeypatch.setattr(image_process.subprocess, 'Popen', launch)
    thread = threading.Thread(target=lambda: image_process.run(
        [sys.executable, '-c', 'import time; time.sleep(30)'], timeout=40))
    thread.start()
    try:
        assert entered.wait(1)
        image_process.shutdown()
        thread.join(timeout=2)
        assert not thread.is_alive()
        assert children[0].poll() is not None
        assert not image_process._processes
        with pytest.raises(OSError, match='shutting down'):
            image_process.run([sys.executable, '-c', 'pass'], timeout=1)
        assert len(children) == 1
    finally:
        image_process.shutdown()
        thread.join(timeout=2)


def test_late_cover_download_does_not_start_file_or_converter_after_shutdown(monkeypatch, tmp_path):
    from media_cli.ui import poster
    entered, release = threading.Event(), threading.Event()
    manager = poster.PosterManager(enabled=lambda: True, cache_dir=lambda: str(tmp_path),
        read_cache_dirs=lambda: [], hovered_show_id=lambda: 'one', request_redraw=lambda: None, loading_frame=lambda: '')
    def fetch(url):
        entered.set()
        assert release.wait(2)
        return b'late image'
    monkeypatch.setattr(poster, 'fetch_cover_bytes', fetch)
    monkeypatch.setattr(poster.tempfile, 'mkstemp', lambda **kw: pytest.fail('Late cover created file'))
    monkeypatch.setattr(poster, 'run_image_process', lambda *a, **kw: pytest.fail('Late converter started'))
    thread = threading.Thread(target=lambda: manager._download({'_id': 'one'}, 'https://example.test/cover',
        'hash', str(tmp_path), str(tmp_path / 'cover.jpg'), settled=True))
    thread.start()
    try:
        assert entered.wait(1)
        image_process.shutdown()
        release.set()
        thread.join(timeout=2)
        assert not thread.is_alive()
        assert not list(tmp_path.iterdir())
    finally:
        release.set()
        thread.join(timeout=2)
