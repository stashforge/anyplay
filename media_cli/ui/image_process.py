"""Owned image tools: capture output, reap on timeout, stop and reject late starts."""
import subprocess
from threading import Lock

_lock = Lock()
_closing = False
_processes = set()


def is_shutting_down():
    with _lock:
        return _closing


def run(command, *, capture_output=True, text=False, timeout, check=False):
    if not capture_output:
        raise ValueError('Image tools must capture output')
    with _lock:
        if _closing:
            raise OSError('Image processing is shutting down')
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=text)
        _processes.add(process)
    try:
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except BaseException:
            process.kill()
            process.communicate()
            raise
        result = subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
        if check:
            result.check_returncode()
        return result
    finally:
        with _lock:
            _processes.discard(process)


def shutdown():
    global _closing
    with _lock:
        _closing = True
        processes = tuple(_processes)
    for process in processes:
        try:
            process.kill()
        except OSError:
            pass
    for process in processes:
        try:
            process.wait(timeout=1)
        except (OSError, subprocess.TimeoutExpired):
            pass
