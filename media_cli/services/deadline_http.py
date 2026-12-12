"""Streaming curl adapter for bounded preparation reads, never media playback."""
from contextlib import contextmanager
from email.message import Message
from urllib.error import HTTPError
import urllib.request

from .request_deadline import has_request_deadline, remaining_timeout


def open_preparation(request, **kwargs):
    if has_request_deadline():
        return open_bounded(request, timeout=kwargs.get("timeout", 12))
    return urllib.request.urlopen(request, **kwargs)


class _Response:
    def __init__(self, response):
        self._response = response
        self._chunks = iter(response.iter_content())
        self._buffer = bytearray()
        self._ended = False
        self.status = response.status_code
        self.url = response.url
        self.headers = Message()
        for key, value in response.headers.items():
            self.headers[key] = str(value)

    def read(self, size=-1):
        remaining_timeout(1)
        while not self._ended and (size < 0 or len(self._buffer) < size):
            remaining_timeout(1)
            try:
                self._buffer.extend(next(self._chunks))
            except StopIteration:
                self._ended = True
        remaining_timeout(1)
        count = len(self._buffer) if size < 0 else min(size, len(self._buffer))
        data = bytes(self._buffer[:count])
        del self._buffer[:count]
        return data


@contextmanager
def open_bounded(request, *, timeout, verify=False):
    """Preserve partial reads and close early for range/HEAD media probes."""
    from curl_cffi import requests
    response = requests.request(
        request.get_method(), request.full_url, data=request.data,
        headers=dict(request.header_items()), timeout=remaining_timeout(timeout),
        impersonate="chrome", verify=verify, stream=True,
    )
    try:
        remaining_timeout(timeout)
        if response.status_code >= 400:
            raise HTTPError(request.full_url, response.status_code, "Preparation HTTP request failed",
                            response.headers, None)
        yield _Response(response)
    finally:
        response.close()
