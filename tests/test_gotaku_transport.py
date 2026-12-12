"""Gotaku connection failures use one fallback and never pretend to be no matches."""
import io
from types import SimpleNamespace

import pytest

from media_cli.providers.gotaku import GotakuProvider


def test_search_recovers_from_primary_timeout_without_changing_query(monkeypatch):
    from curl_cffi import requests
    import json

    calls, closed = [], []
    monkeypatch.setattr('urllib.request.urlopen', lambda *a, **kw: (_ for _ in ()).throw(TimeoutError('read timed out')))

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return SimpleNamespace(status_code=200, url=url, headers={},
                               content=json.dumps({'data': [{'id': 'one', 'name': 'Example'}]}).encode(),
                               close=lambda: closed.append(True))

    monkeypatch.setattr(requests, 'request', request)
    rows = GotakuProvider().search('Example', 'dub')
    assert rows[0]['_id'] == 'one'
    assert len(calls) == 1 and calls[0][0] == 'GET'
    assert 'q=Example' in calls[0][1] and 'track=dub' in calls[0][1]
    assert 'sort=' not in calls[0][1]
    assert closed == [True]


def test_failed_search_is_reported_as_failure_not_empty_results(monkeypatch):
    provider = GotakuProvider()
    monkeypatch.setattr(provider, '_request', lambda *a, **kw: (_ for _ in ()).throw(TimeoutError('unavailable')))
    with pytest.raises(TimeoutError, match='unavailable'):
        provider.search('Example')


def test_waf_response_does_not_trigger_transport_retry(monkeypatch):
    from curl_cffi import requests
    import urllib.request

    def blocked(request, **kwargs):
        raise urllib.error.HTTPError(request.full_url, 403, 'Blocked', {}, io.BytesIO(b'challenge'))

    monkeypatch.setattr(urllib.request, 'urlopen', blocked)
    monkeypatch.setattr(requests, 'request', lambda *a, **kw: pytest.fail('Retry of HTTP rejection'))
    with pytest.raises(urllib.error.HTTPError):
        GotakuProvider().search('Example')


def test_bounded_request_preserves_binary_body_and_remaining_budget(monkeypatch):
    from curl_cffi import requests
    from media_cli.services.request_deadline import request_budget
    import urllib.request

    payload = b'\x0a\x00\xffencrypted\x80'
    timeouts = []
    monkeypatch.setattr(urllib.request, 'urlopen', lambda *a, **kw: pytest.fail('Unbounded transport'))

    def request(method, url, **kwargs):
        timeouts.append(kwargs['timeout'])
        return SimpleNamespace(status_code=200, url=url, headers={}, content=payload, close=lambda: None)

    monkeypatch.setattr(requests, 'request', request)
    with request_budget(2), GotakuProvider()._request(urllib.request.Request('https://gotaku.to/api/v1/test'), timeout=12) as response:
        assert response.read() == payload
    assert 0 < timeouts[0] <= 2
