from types import SimpleNamespace

import pytest

from media_cli.services import catalog, request_deadline as deadlines
from media_cli.services.timeout_policy import PLAYBACK_DEADLINE_PROVIDERS


@pytest.mark.parametrize('provider', sorted(PLAYBACK_DEADLINE_PROVIDERS))
def test_episode_metadata_receives_shared_budget(monkeypatch, provider):
    def sources(*args):
        assert deadlines.has_request_deadline()
        assert 0 < deadlines.remaining_timeout(100) <= 30
        return {'sources': []}
    monkeypatch.setattr(catalog, 'require_provider_operation', lambda *args: None)
    monkeypatch.setattr(catalog, 'get_provider', lambda *args: SimpleNamespace(episode_sources=sources))
    assert catalog.get_episode_data('title', '1', provider_id=provider) == {'sources': []}
    assert not deadlines.has_request_deadline()


@pytest.mark.parametrize('provider', sorted(PLAYBACK_DEADLINE_PROVIDERS))
def test_mirror_worker_receives_budget(monkeypatch, provider):
    from media_cli.core import streams
    def resolve(source, silent=False):
        assert deadlines.has_request_deadline()
        assert 0 < deadlines.remaining_timeout(100) <= 30
        return [source]
    monkeypatch.setattr(streams, 'resolve_source', resolve)
    assert streams._resolve_with_budget({'sourceName': 'demo'}, provider)
    assert not deadlines.has_request_deadline()


def test_torrent_mirror_keeps_native_timeout(monkeypatch):
    from media_cli.core import streams
    def resolve(*args, **kwargs):
        assert not deadlines.has_request_deadline()
        return []
    monkeypatch.setattr(streams, 'resolve_source', resolve)
    streams._resolve_with_budget({'type': 'torrent'}, 'animexin')


def test_nested_playback_budget_cannot_extend_parent(monkeypatch):
    clock = [10.0]
    monkeypatch.setattr(deadlines.time, 'monotonic', lambda: clock[0])
    with deadlines.request_budget(5):
        with deadlines.playback_budget('anidbapp', 'metadata'):
            assert deadlines.remaining_timeout(100) == 5
            clock[0] += 6
            with pytest.raises(deadlines.RequestDeadlineExceeded):
                deadlines.remaining_timeout(12)
            # Propagate expiry through the outer playback context as well.
            clock[0] = 14.0
    assert not deadlines.has_request_deadline()


def test_bounded_extractor_never_falls_back_to_urllib(monkeypatch):
    from media_cli.extractors import base
    def failed(*args, **kwargs):
        assert 0 < kwargs['timeout'] <= 1
        raise TimeoutError('bounded request')
    monkeypatch.setattr(base, 'optional_curl_requests', lambda: SimpleNamespace(get=failed))
    monkeypatch.setattr(base.urllib.request, 'urlopen', lambda *a, **k: pytest.fail('Unbounded fallback'))
    with deadlines.request_budget(1), pytest.raises(TimeoutError):
        base.BaseExtractor().fetch_page('https://example.test')


def test_anipm_html_uses_bounded_transport(monkeypatch):
    from media_cli.providers.shared import anipm_sources
    from media_cli.services.browser_access import integration
    def get(url, **kwargs):
        assert deadlines.has_request_deadline()
        assert kwargs['headers'] == {'Referer': 'https://example.test/'}
        return SimpleNamespace(status=200, body='playlist')
    monkeypatch.setattr(integration, 'normal_response', get)
    with deadlines.request_budget(1):
        assert anipm_sources.request_html('https://example.test', extra_hdrs={'Referer': 'https://example.test/'}) == 'playlist'


def test_reanime_post_uses_remaining_budget_and_closes(monkeypatch):
    from media_cli.providers.reanime import ReAnimeProvider
    closed = []
    response = SimpleNamespace(status_code=200, text='{"ok":true}', close=lambda: closed.append(True))
    def post(url, **kwargs):
        assert 0 < kwargs['timeout'] <= 1
        assert kwargs['data'] == b'{"id":1}'
        return response
    provider = ReAnimeProvider()
    monkeypatch.setattr(provider, '_get_session', lambda: SimpleNamespace(post=post))
    with deadlines.request_budget(1):
        assert provider._post_json('https://example.test', {'id': 1}) == {'ok': True}
    assert closed == [True]
