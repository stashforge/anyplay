"""Transport-level budgets stop slow responses and prevent fresh retry budgets."""
import time
from types import SimpleNamespace

import pytest

from media_cli.services import request_deadline as budget
from media_cli.services.browser_access import integration


def test_fallback_requests_share_remaining_budget(monkeypatch):
    from curl_cffi import requests

    clock = [10.0]
    seen = []
    monkeypatch.setattr(budget.time, 'monotonic', lambda: clock[0])

    def get(url, **kwargs):
        seen.append(kwargs['timeout'])
        clock[0] += 3
        return SimpleNamespace(url=url, status_code=200, text='ok', headers={})

    monkeypatch.setattr(requests, 'get', get)
    with budget.request_budget(5):
        assert integration.normal_response('https://example.test', timeout=8).body == 'ok'
        with pytest.raises(budget.RequestDeadlineExceeded):
            integration.normal_response('https://example.test', timeout=8)
        with pytest.raises(budget.RequestDeadlineExceeded):
            integration.normal_response('https://example.test', timeout=8)
    assert seen == [5, 2]


def test_bounded_transport_does_not_fall_back_to_unbounded_urllib(monkeypatch):
    from curl_cffi import requests

    def failed(*args, **kwargs):
        raise TimeoutError('curl timeout')

    monkeypatch.setattr(requests, 'get', failed)
    monkeypatch.setattr(integration.urllib.request, 'urlopen', lambda *a, **kw: pytest.fail('Unbounded fallback'))
    with budget.request_budget(1), pytest.raises(TimeoutError):
        integration.normal_response('https://example.test')


@pytest.mark.parametrize("transport", ["wordpress", "json", "anilist", "reanime", "anidb_signed", "anidb_metadata", "extractor", "preparation"])
def test_transport_stops_slow_drip_response_at_total_deadline(transport, monkeypatch):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    from media_cli.providers.shared.wordpress import fetch_html

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Length', '100')
            self.end_headers()
            try:
                for _ in range(100):
                    self.wfile.write(b'x')
                    self.wfile.flush()
                    time.sleep(.03)
            except (BrokenPipeError, ConnectionResetError):
                pass

        do_POST = do_GET

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        began = time.monotonic()
        url = f'http://127.0.0.1:{server.server_port}/'
        with budget.request_budget(.25), pytest.raises(Exception) as failure:
            if transport == "wordpress":
                fetch_html(url, timeout=8)
            elif transport == "extractor":
                from media_cli.extractors.base import BaseExtractor
                BaseExtractor().fetch_page(url)
            elif transport == "preparation":
                from urllib.request import Request
                from media_cli.services.deadline_http import open_preparation
                with open_preparation(Request(url), timeout=8) as response:
                    response.read()
            elif transport == "json":
                from media_cli.services.http import request_json
                request_json(url)
            elif transport == "anidb_metadata":
                from media_cli.providers.anidbapp import AniDBApp
                AniDBApp()._fetch_json(url)
            elif transport == "anidb_signed":
                from media_cli.providers import anidbapp
                monkeypatch.setattr(anidbapp, "PLAY_BASE", url.rstrip('/'))
                anidbapp.AniDBApp()._play_json("/episodes", id="1000000001")
            elif transport == "reanime":
                from media_cli.providers.reanime import ReAnimeProvider
                provider = ReAnimeProvider()
                provider.domains = [url.rstrip('/')]
                try:
                    provider._fetch_json("/catalog")
                finally:
                    if provider._session is not None:
                        provider._session.close()
            else:
                from urllib.request import Request
                from media_cli.services.http import anilist_urlopen
                anilist_urlopen(Request(url, data=b'{}'))
        elapsed = time.monotonic() - began
        assert isinstance(failure.value, budget.RequestDeadlineExceeded) or 'tim' in str(failure.value).lower()
        assert elapsed < 1.0
    finally:
        server.shutdown()
        server.server_close()
        thread.join(1)


def test_json_requests_share_deadline_and_preserve_payload_and_headers(monkeypatch):
    from curl_cffi import requests
    from media_cli.services.http import request_json

    clock = [10.0]
    calls, closed = [], []
    monkeypatch.setattr(budget.time, "monotonic", lambda: clock[0])

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        clock[0] += 3
        return SimpleNamespace(status_code=200, headers={"Content-Type": "application/json"},
                               content=b'{"ok": true}', close=lambda: closed.append(True))

    monkeypatch.setattr(requests, "request", request)
    with budget.request_budget(5):
        assert request_json("https://example.test/api", data=b'{}', extra_hdrs={"Referer": "https://example.test"}) == {"ok": True}
        with pytest.raises(budget.RequestDeadlineExceeded):
            request_json("https://example.test/api")
        with pytest.raises(budget.RequestDeadlineExceeded):
            request_json("https://example.test/api")
    assert [call[2]["timeout"] for call in calls] == [5, 2]
    assert calls[0][0] == "POST" and calls[0][2]["data"] == b'{}'
    assert calls[0][2]["headers"]["Referer"] == "https://example.test"
    assert calls[0][2]["allow_redirects"] is False
    assert len(closed) == 2


def test_json_deadline_failure_does_not_reconnect_through_socket_pool(monkeypatch):
    from curl_cffi import requests
    from media_cli.services import http

    calls = []

    def failed(*args, **kwargs):
        calls.append(True)
        raise TimeoutError("curl total timeout")

    monkeypatch.setattr(requests, "request", failed)
    monkeypatch.setattr(http._GLOBAL_POOL, "_get_conn", lambda *a, **kw: pytest.fail("Socket fallback"))
    with budget.request_budget(1), pytest.raises(TimeoutError):
        http.request_json("https://example.test/api")
    assert len(calls) == 1


def test_reanime_domain_fallbacks_share_budget_without_urllib(monkeypatch):
    from media_cli.providers.reanime import ReAnimeProvider
    from media_cli.providers import reanime

    clock = [10.0]
    calls = []
    monkeypatch.setattr(budget.time, "monotonic", lambda: clock[0])

    def get(url, **kwargs):
        calls.append((url, kwargs["timeout"]))
        clock[0] += kwargs["timeout"]
        raise TimeoutError("curl timeout")

    provider = ReAnimeProvider()
    provider._session = SimpleNamespace(get=get)
    monkeypatch.setattr(reanime.urllib.request, "urlopen", lambda *a, **kw: pytest.fail("Unbounded fallback"))
    with budget.request_budget(20), pytest.raises(budget.RequestDeadlineExceeded):
        provider._fetch_json("/catalog")
    assert [timeout for _, timeout in calls] == [12, 8]
    assert len({url for url, _ in calls}) == 2


def test_reanime_bounded_success_keeps_session_headers_and_closes_response():
    from media_cli.providers.reanime import ReAnimeProvider

    calls, closed = [], []

    def get(url, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(status_code=200, text='{"success":true}', close=lambda: closed.append(True))

    provider = ReAnimeProvider()
    session = SimpleNamespace(get=get)
    provider._session = session
    with budget.request_budget(2):
        assert provider._fetch_json("/catalog", referer="https://example.test/") == {"success": True}
    assert provider._session is session
    assert calls[0]["headers"]["Referer"] == "https://example.test/"
    assert 0 < calls[0]["timeout"] <= 2
    assert closed == [True]


def test_anidb_signed_clock_retry_shares_budget_and_preserves_form(monkeypatch):
    from media_cli.providers import anidbapp
    from media_cli.services import requirements
    import hashlib
    import hmac

    clock = [10.0]
    calls, closed = [], []
    monkeypatch.setattr(budget.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(anidbapp.time, "time", lambda: 1000)
    monkeypatch.setattr(anidbapp.secrets, "token_bytes", lambda n: b"a" * n)
    monkeypatch.setattr(anidbapp.urllib.request, "urlopen", lambda *a, **kw: pytest.fail("Unbounded fallback"))

    def post(url, **kwargs):
        calls.append(kwargs)
        headers = {key.lower(): value for key, value in kwargs["headers"].items()}
        timestamp = "1000" if len(calls) == 1 else "1020"
        canonical = "\n".join(("POST", "/episodes", hashlib.sha256(kwargs["data"]).hexdigest(),
                                 timestamp, "YWFhYWFhYWFhYWFhYWFhYQ", anidbapp.KYOTO_VERSION))
        assert headers["x-kyoto-sig"] == hmac.new(anidbapp.KYOTO_KEY, canonical.encode(), hashlib.sha256).hexdigest()
        assert kwargs["data"] == b"id=1000000001"
        assert kwargs["allow_redirects"] is False
        clock[0] += 3
        kwargs["content_callback"](b'{"list": []}')
        return SimpleNamespace(status_code=401 if len(calls) == 1 else 200,
                               headers={"Date": "Thu, 01 Jan 1970 00:17:00 GMT"},
                               close=lambda: closed.append(True))

    monkeypatch.setattr(requirements, "optional_curl_requests", lambda: SimpleNamespace(post=post))
    with budget.request_budget(7):
        assert anidbapp.AniDBApp()._play_json("/episodes", id="1000000001") == {"list": []}
    assert [call["timeout"] for call in calls] == [7, 4]
    assert len(closed) == 2


def test_anidb_signed_budget_keeps_response_size_limit(monkeypatch):
    from media_cli.providers import anidbapp
    from media_cli.services import requirements

    monkeypatch.setattr(anidbapp, "MAX_API_JSON_BYTES", 4)
    closed = []

    def post(url, **kwargs):
        kwargs["content_callback"](b"12345")
        return SimpleNamespace(status_code=200, headers={}, close=lambda: closed.append(True))

    monkeypatch.setattr(requirements, "optional_curl_requests", lambda: SimpleNamespace(post=post))
    with budget.request_budget(1), pytest.raises(ValueError, match="too large"):
        anidbapp.AniDBApp()._play_json("/episodes", id="1000000001")
    assert closed == [True]


def test_anidb_metadata_and_signed_requests_share_one_budget(monkeypatch):
    from curl_cffi import requests
    from media_cli.providers.anidbapp import AniDBApp, NAV_HEADERS
    from media_cli.services import requirements

    clock = [10.0]
    calls = []
    monkeypatch.setattr(budget.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(integration.urllib.request, "urlopen", lambda *a, **kw: pytest.fail("Unbounded fallback"))

    def get(url, **kwargs):
        calls.append(("GET", kwargs))
        clock[0] += 12
        return SimpleNamespace(url=url, status_code=200, headers={}, text='{"id": 1000000001}')

    def post(url, **kwargs):
        calls.append(("POST", kwargs))
        kwargs["content_callback"](b'{"list": []}')
        return SimpleNamespace(status_code=200, headers={}, close=lambda: None)

    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(requirements, "optional_curl_requests", lambda: SimpleNamespace(post=post))
    provider = AniDBApp()
    with budget.request_budget(20):
        assert provider._fetch_json("https://example.test/api/post") == {"id": 1000000001}
        assert provider._play_json("/episodes", id="1000000001") == {"list": []}
    assert [options["timeout"] for _, options in calls] == [12, 8]
    assert all(calls[0][1]["headers"][key] == value for key, value in NAV_HEADERS.items())


def test_anidb_metadata_non_success_keeps_existing_status_handling(monkeypatch):
    from curl_cffi import requests
    from media_cli.providers.anidbapp import AniDBApp

    monkeypatch.setattr(requests, "get", lambda url, **kw: SimpleNamespace(
        url=url, status_code=403, headers={}, text="Blocked"))
    with budget.request_budget(1):
        provider = AniDBApp()
        assert provider._fetch("https://example.test/api/post", {}) == (403, "Blocked")
        assert provider._fetch_json("https://example.test/api/post") is None
