from urllib.parse import parse_qs, urlsplit

import pytest

from media_cli.providers.anipm import AniPMProvider
from media_cli.services.request_deadline import request_budget, remaining_timeout


@pytest.mark.parametrize('language,hardsub,channel', [('sub', False, 'sub'), ('dub', False, 'dub'), ('sub', True, 'subhard'), ('dub', True, 'dubhard')])
def test_current_bootstrap_preserves_channel_and_deadline(monkeypatch, language, hardsub, channel):
    from media_cli.providers.shared.anipm_sources import resolve
    calls = []
    def fetch(url, **kwargs):
        assert 0 < remaining_timeout(100) <= 30
        calls.append((urlsplit(url), kwargs['extra_hdrs']))
        path = urlsplit(url).path
        if path == '/api/anime/ani/20':
            return {'id': 20, 'source': 'anilist'}
        if path == '/api/anime/playback-bootstrap/anilist/20':
            return {'settlarSelection': 'selection + secret', 'skip': {'op': {'start': 10, 'end': 90}}}
        if path == '/api/anime/settlar/session':
            return {'embedUrl': 'https://embed.settlar.io/?t=private%2Btoken', 'expiresAt': 2000}
        if path == '/api/embed/session':
            return {'source': 'https://media.settlar.io/master', 'kind': 'hls', 'subtitles': []}
        pytest.fail('Unexpected playback route')
    with request_budget(30):
        result = resolve('20', '1', language, hardsub=hardsub, fetch_html=lambda *a, **k: '<html></html>',
                         fetch_json=fetch, clock=lambda: 1000)
    assert result
    assert parse_qs(calls[1][0].query) == {'ep': ['1'], 'lang': [language]}
    assert parse_qs(calls[2][0].query) == {'selection': ['selection + secret'], 'provider': ['anipm'],
                                         'ep': ['1'], 'channel': [channel], 'telemetry': ['0']}
    assert parse_qs(calls[3][0].query) == {'t': ['private+token']}
    assert all('Origin' not in headers for _, headers in calls)
    assert calls[-1][1]['Referer'] == 'https://ani.pm/'
    source = result['episode']['sourceUrls'][0]
    assert source['expiresAt'] == 2000
    assert source['skip_intervals'][0]['type'] == 'op'
    assert source['allow_ytdlp_expansion'] is False


def test_default_playback_json_uses_chrome_transport(monkeypatch):
    from types import SimpleNamespace
    from media_cli.services.browser_access import integration
    calls = []
    monkeypatch.setattr(integration, 'normal_response', lambda url, **kwargs:
                        calls.append(kwargs) or SimpleNamespace(status=200, body='{"ok":true}'))
    with request_budget(30):
        assert AniPMProvider()._playback_json('https://example.test', extra_hdrs={'Accept': 'application/json'}) == {'ok': True}
    assert calls == [{'headers': {'Accept': 'application/json'}, 'timeout': 8}]
