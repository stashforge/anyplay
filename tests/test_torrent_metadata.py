from types import SimpleNamespace
import pytest
from media_cli.torrents.metadata import video_inventory, fetch_video_inventory
from test_torrent_runtime import FakeInfo


def test_inventory_keeps_original_indexes_and_rejects_unsafe_paths():
    assert video_inventory(FakeInfo([('batch/readme.txt',10), ('batch/E01.mkv',100), ('batch/E02.mp4',200)])) == (
        {'index':1,'path':'batch/E01.mkv','size':100}, {'index':2,'path':'batch/E02.mp4','size':200})
    with pytest.raises(ValueError, match='unsafe'):
        video_inventory(FakeInfo([('../escape.mkv',100)]))


def test_preview_stays_upload_only_and_removes_handle():
    flags = SimpleNamespace(upload_mode=4, auto_managed=2, paused=1)
    params = SimpleNamespace(flags=3)
    events = []
    handle = SimpleNamespace(has_metadata=lambda:True,
        torrent_file=lambda:FakeInfo([('episode.mkv',100)]), pause=lambda:events.append('paused'),
        status=lambda:SimpleNamespace(num_peers=1,num_seeds=1,download_rate=0,progress=0))
    def add(value):
        assert value.flags & 4 and not value.flags & 3
        events.append('added')
        return handle
    session = SimpleNamespace(add_torrent=add,remove_torrent=lambda h:events.append('removed'))
    lt = SimpleNamespace(torrent_flags=flags,parse_magnet_uri=lambda magnet:params,session=lambda options:session)
    assert fetch_video_inventory('magnet:test',lt_module=lt)[0]['index'] == 0
    assert events == ['added','paused','removed']


def test_provider_file_catalog_cached_and_selected_index_reaches_source(monkeypatch):
    from media_cli.providers.torrent import TorrentProvider
    calls=[]
    def inventory(magnet):
        calls.append(magnet)
        return ({'index':1,'path':'Batch/E01.mkv','size':100}, {'index':3,'path':'Batch/E02.mkv','size':200})
    monkeypatch.setattr('media_cli.torrents.metadata.fetch_video_inventory',inventory)
    provider=TorrentProvider(search_fn=lambda q:[])
    cat=provider.episode_catalog('a'*40)
    assert cat['ids'] == ['2','4']
    provider.episode_catalog('a'*40,'dub')
    assert len(calls) == 1
    source=provider.episode_sources('a'*40,'4')['episode']['sourceUrls'][0]
    assert source['torrent']['file_index'] == 3
    assert source['torrent']['file_path'] == 'Batch/E02.mkv'
    with pytest.raises(ValueError,match='not in'):
        provider.episode_sources('a'*40,'1')


def test_registry_reuses_torrent_inventory_across_catalog_and_source_calls(monkeypatch):
    from media_cli.providers import get_provider
    from media_cli.torrents.models import TorrentResult
    from unittest.mock import Mock
    request = lambda *args, **kwargs: None
    inventory = Mock(return_value=({'index': 3, 'path': 'Batch/E02.mkv', 'size': 200},))
    monkeypatch.setattr('media_cli.torrents.metadata.fetch_video_inventory', inventory)
    search_provider = get_provider('torrent', request)
    search_provider._remember(TorrentResult('nyaa', 'Batch', 'b' * 40, seeders=20))
    catalog_provider = get_provider('torrent', request)
    assert catalog_provider is search_provider
    assert catalog_provider.episode_catalog('b' * 40)['ids'] == ['4']
    assert get_provider('torrent', request).episode_catalog('b' * 40, 'dub')['ids'] == ['4']
    source = get_provider('torrent', request).episode_sources('b' * 40, '4')
    assert source['episode']['sourceUrls'][0]['torrent']['file_index'] == 3
    inventory.assert_called_once()


def test_parallel_translations_share_one_metadata_fetch(monkeypatch):
    from concurrent.futures import Future, ThreadPoolExecutor
    from threading import Event
    from media_cli.providers.torrent import TorrentProvider
    started, release, waiting = Event(), Event(), Event()
    calls = []

    class ObservedFuture(Future):
        def result(self, *args, **kwargs):
            waiting.set()
            return super().result(*args, **kwargs)

    def inventory(magnet):
        calls.append(magnet)
        started.set()
        assert release.wait(2)
        return ({'index': 1, 'path': 'Episode.mkv', 'size': 100},)

    monkeypatch.setattr('media_cli.providers.torrent.Future', ObservedFuture)
    monkeypatch.setattr('media_cli.torrents.metadata.fetch_video_inventory', inventory)
    provider = TorrentProvider()
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(provider.episode_catalog, 'c' * 40, 'sub')
        assert started.wait(2)
        second = pool.submit(provider.episode_catalog, 'c' * 40, 'dub')
        try:
            assert waiting.wait(2)
        finally:
            release.set()
        assert first.result()['ids'] == second.result()['ids'] == ['2']
    assert len(calls) == 1


def test_failed_metadata_fetch_can_be_retried(monkeypatch):
    from unittest.mock import Mock
    from media_cli.providers.torrent import TorrentProvider
    fetch = Mock(side_effect=[RuntimeError('no peers'), ({'index': 0, 'path': 'Episode.mkv', 'size': 100},)])
    monkeypatch.setattr('media_cli.torrents.metadata.fetch_video_inventory', fetch)
    provider = TorrentProvider()
    with pytest.raises(RuntimeError, match='no peers'):
        provider.episode_catalog('d' * 40)
    assert provider.episode_catalog('d' * 40)['ids'] == ['1']
    assert fetch.call_count == 2
