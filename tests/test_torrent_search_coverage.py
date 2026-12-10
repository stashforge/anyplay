"""Coverage and transport regressions without making live index requests."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from media_cli.torrents import clients, public_search
from media_cli.torrents.models import TorrentResult


def records(start, count):
    return [TorrentResult("knaben", f"Release {i}", f"{i:040x}", seeders=10)
            for i in range(start, start + count)]


def test_knaben_fetches_next_page_and_respects_limit(monkeypatch):
    response = MagicMock()
    response.__enter__.return_value.read.return_value = b'<tbody></tbody>'
    fetch = MagicMock(return_value=response)
    monkeypatch.setattr(public_search, 'urlopen', fetch)
    pages = iter([records(0, 50), records(50, 50)])
    monkeypatch.setattr(public_search, 'parse_knaben', lambda body: next(pages))
    assert len(public_search.fetch_knaben('oshi no ko', 100, 0)) == 100
    assert fetch.call_count == 2
    assert '/oshi%20no%20ko/0/2/seeders' in fetch.call_args.args[0].full_url


def test_knaben_deduplicates_pages_and_applies_offset(monkeypatch):
    response = MagicMock()
    response.__enter__.return_value.read.return_value = b'<tbody></tbody>'
    monkeypatch.setattr(public_search, 'urlopen', lambda *a, **k: response)
    pages = iter([records(0, 50), records(40, 50)])
    monkeypatch.setattr(public_search, 'parse_knaben', lambda body: next(pages))
    assert public_search.fetch_knaben('example', 50, 10) == records(10, 50)


@pytest.mark.parametrize('second', [[], records(0, 50)])
def test_knaben_stops_on_empty_or_repeated_pages(monkeypatch, second):
    response = MagicMock()
    response.__enter__.return_value.read.return_value = b'<tbody></tbody>'
    fetch = MagicMock(return_value=response)
    monkeypatch.setattr(public_search, 'urlopen', fetch)
    pages = iter([records(0, 50), second])
    monkeypatch.setattr(public_search, 'parse_knaben', lambda body: next(pages))
    assert public_search.fetch_knaben('example', 100, 0) == records(0, 50)
    assert fetch.call_count == 2


def test_knaben_keeps_results_if_later_page_fails(monkeypatch):
    response = MagicMock()
    response.__enter__.return_value.read.return_value = b'<tbody></tbody>'
    fetch = MagicMock(side_effect=[response, OSError('unavailable')])
    monkeypatch.setattr(public_search, 'urlopen', fetch)
    monkeypatch.setattr(public_search, 'parse_knaben', lambda body: records(0, 50))
    assert public_search.fetch_knaben('example', 100, 0) == records(0, 50)


def test_nyaa_uses_available_browser_transport(monkeypatch):
    response = MagicMock(text='<rss/>')
    get = MagicMock(return_value=response)
    monkeypatch.setattr(clients, 'optional_curl_requests', lambda: SimpleNamespace(get=get))
    monkeypatch.setattr(clients, 'urlopen', MagicMock(side_effect=AssertionError('extra request')))
    assert clients.fetch_nyaa_rss('oshi no ko', 50, 0) == '<rss/>'
    get.assert_called_once()
    assert get.call_args.args[0] == 'https://nyaa.si/?page=rss&q=oshi+no+ko'
    assert get.call_args.kwargs == {
        'headers': clients.NYAA_HEADERS, 'impersonate': 'chrome', 'timeout': 20.0,
    }
    assert clients.NYAA_HEADERS['Accept-Language'] == 'en-US,en;q=0.9'
    assert 'Chrome/126.0.0.0' in clients.NYAA_HEADERS['User-Agent']
    response.raise_for_status.assert_called_once()


def test_nyaa_does_not_retry_http_failures(monkeypatch):
    response = MagicMock()
    response.raise_for_status.side_effect = RuntimeError('429')
    get = MagicMock(return_value=response)
    monkeypatch.setattr(clients, 'optional_curl_requests', lambda: SimpleNamespace(get=get))
    fallback = MagicMock()
    monkeypatch.setattr(clients, 'urlopen', fallback)
    with pytest.raises(RuntimeError, match='429'):
        clients.fetch_nyaa_rss('example', 50, 0)
    get.assert_called_once()
    fallback.assert_not_called()


def test_nyaa_works_without_optional_transport(monkeypatch):
    monkeypatch.setattr(clients, 'optional_curl_requests', lambda: None)
    response = MagicMock()
    response.__enter__.return_value.read.return_value = b'<rss/>'
    fetch = MagicMock(return_value=response)
    monkeypatch.setattr(clients, 'urlopen', fetch)
    assert clients.fetch_nyaa_rss('example', 50, 0) == '<rss/>'
    fetch.assert_called_once()
    request = fetch.call_args.args[0]
    assert request.full_url == 'https://nyaa.si/?page=rss&q=example'
    assert request.get_header('Accept-language') == clients.NYAA_HEADERS['Accept-Language']
    assert request.get_header('User-agent') == clients.NYAA_HEADERS['User-Agent']


def test_nyaa_retries_transport_reset_once_with_http1(monkeypatch):
    from curl_cffi.curl import CurlError
    from curl_cffi import CurlHttpVersion
    response = MagicMock(text='<rss/>')
    get = MagicMock(side_effect=[CurlError('connection reset', 35), response])
    monkeypatch.setattr(clients, 'optional_curl_requests', lambda: SimpleNamespace(get=get))
    monkeypatch.setattr(clients.time, 'sleep', lambda seconds: None)
    assert clients.fetch_nyaa_rss('example', 50, 0) == '<rss/>'
    assert get.call_count == 2
    assert get.call_args.kwargs['http_version'] == CurlHttpVersion.V1_1
    assert 0 < get.call_args.kwargs['timeout'] <= 20


def test_nyaa_reset_retry_is_bounded_and_timeout_is_not_retried(monkeypatch):
    from curl_cffi.curl import CurlError
    get = MagicMock(side_effect=CurlError('connection reset', 56))
    monkeypatch.setattr(clients, 'optional_curl_requests', lambda: SimpleNamespace(get=get))
    monkeypatch.setattr(clients.time, 'sleep', lambda seconds: None)
    with pytest.raises(CurlError):
        clients.fetch_nyaa_rss('example', 50, 0)
    assert get.call_count == 2
    get.reset_mock(side_effect=True)
    get.side_effect = CurlError('timeout', 28)
    with pytest.raises(CurlError):
        clients.fetch_nyaa_rss('example', 50, 0)
    get.assert_called_once()
