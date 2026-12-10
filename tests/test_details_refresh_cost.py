from copy import deepcopy
from threading import Event, Thread

from media_cli.app import show_view_data
from media_cli.app.history_persistence import HistoryWriter, flush_history_writes
from media_cli.core import storage


def test_title_projection_reused_until_nested_data_or_display_mode_changes(monkeypatch):
    show_view_data._details_cache.clear()
    show = dict(_id='cache-test', name='Title', englishName='English', episodeCount=12,
                availableEpisodes={'sub': 10, 'dub': 5}, _local_progress=3)
    original = deepcopy(show)
    first = show_view_data.build_show_detail_lines(show, 'sub')
    assert show_view_data.build_show_detail_lines(show, 'sub') is first
    assert show == original
    show['availableEpisodes']['sub'] = 11
    updated = show_view_data.build_show_detail_lines(show, 'sub')
    assert updated is not first and updated.metadata.table_values != first.metadata.table_values
    assert show_view_data.build_show_detail_lines(show, 'dub') is not updated
    assert show_view_data.build_show_detail_lines(show, 'sub', local_only=True) is not updated
    assert show_view_data.build_show_detail_lines(show, 'sub', primary='Other').title != updated.title
    monkeypatch.setattr(show_view_data, 'get_cached_title_language', lambda: 'different')
    assert show_view_data.build_show_detail_lines(show, 'sub') is not updated
    online = show_view_data.build_show_detail_lines(show, 'sub')
    offline = show_view_data.is_confirmed_offline()
    monkeypatch.setattr(show_view_data, 'is_confirmed_offline', lambda: not offline)
    assert show_view_data.build_show_detail_lines(show, 'sub') is not online


def test_history_writer_does_not_block_ui_and_freezes_ordered_batches():
    entered, release, closed = Event(), Event(), Event()
    writes = []
    def save(entries):
        entered.set()
        assert release.wait(3)
        writes.append(entries)
    writer = HistoryWriter(save)
    entries = [dict(show=dict(name='First'))]
    try:
        writer.submit(entries)
        assert entered.wait(2)
        entries[0]['show']['name'] = 'Second'
        writer.submit(entries)
        closer = Thread(target=lambda: (writer.close(), closed.set()))
        closer.start()
        assert not closed.wait(.02)
    finally:
        release.set()
        writer.close()
    closer.join(2)
    assert closed.is_set()
    assert [batch[0]['show']['name'] for batch in writes] == ['First', 'Second']


def test_shutdown_flushes_pending_history_and_failed_batch_does_not_stop_later_save(caplog):
    writes = []
    def save(entries):
        if entries[0]['fail']:
            raise OSError('disk unavailable')
        writes.extend(entries)
    writer = HistoryWriter(save)
    writer.submit([{'fail': True}])
    writer.submit([{'fail': False}])
    flush_history_writes()
    assert writes == [{'fail': False}]
    assert 'Background history save failed' in caplog.text


def test_scalar_progress_uses_published_snapshot_during_history_transaction(monkeypatch):
    show = dict(_id='one', _provider='example', name='First')
    snapshot = [dict(show=show, translation_type='sub', episode='3', progress=3)]
    monkeypatch.setattr(storage, '_history_cache', snapshot)
    def unexpected():
        raise AssertionError('Scalar progress lookup must not clone the entire history')
    monkeypatch.setattr(storage, 'load_history', unexpected)
    entered, release = Event(), Event()
    def transaction():
        with storage._history_lock:
            entered.set()
            release.wait(2)
    worker = Thread(target=transaction)
    worker.start()
    try:
        assert entered.wait(2)
        assert storage.get_local_progress(show) == 3
        newer = deepcopy(snapshot)
        newer[0].update(episode='4', progress=4)
        monkeypatch.setattr(storage, '_history_cache', newer)
        assert storage.get_local_progress(show) == 4
        assert snapshot[0]['progress'] == 3
        assert storage.get_local_progress(show, history_entries=snapshot) == 3
    finally:
        release.set()
        worker.join(2)


def test_progress_matching_reuses_only_current_history_and_catalog(monkeypatch):
    show = dict(_id='cached-progress', _provider='example', name='Title',
                _episode_ids=['3'], _episode_labels={'3': '3'})
    history = [dict(show=deepcopy(show), translation_type='sub', episode='3', progress=3)]
    monkeypatch.setattr(storage, '_history_cache', history)
    calls = []
    original = storage.history_domain.local_progress
    def calculate(*args):
        calls.append(True)
        return original(*args)
    monkeypatch.setattr(storage.history_domain, 'local_progress', calculate)
    assert storage.get_local_progress(show) == '3'
    assert storage.get_local_progress(show) == '3'
    assert len(calls) == 1
    show['_episode_labels']['3'] = '4'
    assert storage.get_local_progress(show) == '4'
    assert len(calls) == 2
    newer = deepcopy(history)
    newer[0].update(episode='7', progress=7)
    monkeypatch.setattr(storage, '_history_cache', newer)
    assert storage.get_local_progress(show) == '7'
    assert len(calls) == 3
    storage.get_local_progress(show, 'dub')
    assert len(calls) == 4


def test_loading_menu_reuses_projection_but_accepts_real_changes(monkeypatch):
    from media_cli.app import details_menu_view as menu
    from media_cli.app.details_menu_view import DetailsMenuOption
    menu._view_cache.clear()
    source = dict(_id='menu-cache', name='Title', availableEpisodes={'sub': 3})
    options = (DetailsMenuOption('REPLAY', 'Replay', 'loading'),)
    calls = []
    original = menu._build_details_menu_view
    def build(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)
    monkeypatch.setattr(menu, '_build_details_menu_view', build)
    def read(**kwargs):
        return menu.build_details_menu_view(source, options, view_id='details:cache', image_key='cache',
                                           ttype='sub', loading_message='Loading', **kwargs)
    first = read(loading_indicator='0')
    for i in range(1, 20):
        tick = read(loading_indicator=str(i))
        assert tick.items is first.items and tick.details is first.details
        assert tick.footer_statuses[0].indicator == str(i)
    assert len(calls) == 1
    source['availableEpisodes']['sub'] = 4
    updated = read()
    assert updated.details != first.details and len(calls) == 2
    options = (DetailsMenuOption('CONTINUE', 'Continue', 'ready'),)
    ready = read()
    assert ready.items[0].id == 'action:CONTINUE' and len(calls) == 3
    feedback = read(feedback='Unavailable')
    assert not feedback.footer_statuses and feedback.footer.statuses[0].message == 'Unavailable'
    assert len(calls) == 4
