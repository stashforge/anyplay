"""Returning to History sees persisted playback without restarting the app."""
import json
from copy import deepcopy
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace

import pytest

from media_cli.context import FLAGS, CliFlags, MachineState, UiState
from media_cli.core import storage
from media_cli.state import paths


def entry(identity, progress='1'):
    return dict(show=dict(_id=identity, _provider='example', name=identity,
                          status='RELEASING', episodeCount=10, availableEpisodes={'sub': 10}),
                episode=progress, progress=int(progress), translation_type='sub', timestamp=100)


def persist(entries):
    storage._atomic_write_json(paths.HISTORY_PATH, entries, indent=2)


def test_refresh_sees_new_title_after_empty_history_was_cached():
    assert storage.load_history() == []
    persist([entry('New title')])
    assert storage.load_history() == []
    assert storage.load_history(refresh=True)[0]['show']['_id'] == 'New title'


def test_refresh_updates_progress_and_order_without_mutating_old_snapshot():
    persist([entry('Old title'), entry('Other title')])
    before = storage.load_history()
    updated = [entry('Other title', '4'), entry('Old title')]
    persist(updated)
    assert storage.load_history(refresh=True) == updated
    assert before[0]['show']['_id'] == 'Old title'
    assert before[1]['episode'] == '1'
    assert storage.load_history() == updated


def test_refresh_preserves_incognito_session_history(monkeypatch):
    normal = [entry('Normal disk history')]
    persist(normal)
    monkeypatch.setattr(FLAGS, 'incognito_mode', True)
    private = [entry('Private session')]
    monkeypatch.setattr(storage, '_history_cache', deepcopy(private))
    assert storage.load_history(refresh=True) == private
    assert json.loads(Path(paths.HISTORY_PATH).read_text()) == normal


def test_initial_cached_read_cannot_overwrite_concurrent_history_write(monkeypatch):
    old, new = [entry('Old title')], [entry('New title'), entry('Old title')]
    persist(old)
    reading, release, writing, written = Event(), Event(), Event(), Event()
    original = storage.list_state.load_json_list
    result, errors = [], []

    def held_read(*args):
        value = original(*args)
        reading.set()
        assert release.wait(2)
        return value

    def read():
        try:
            result.append(storage.load_history())
        except Exception as exc:
            errors.append(exc)

    def write():
        writing.set()
        try:
            storage.save_refreshed_history(new)
            written.set()
        except Exception as exc:
            errors.append(exc)

    monkeypatch.setattr(storage.list_state, 'load_json_list', held_read)
    reader, writer = Thread(target=read), Thread(target=write)
    reader.start()
    try:
        assert reading.wait(1)
        writer.start()
        assert writing.wait(1)
        assert not written.wait(0.05)
    finally:
        release.set()
        reader.join(2)
        if writer.ident is not None:
            writer.join(2)
    assert not errors
    assert not reader.is_alive() and not writer.is_alive()
    assert result == [old]
    assert written.is_set()
    assert storage.load_history() == new


@pytest.mark.parametrize('separate_writer', [False, True])
def test_history_reentry_displays_newly_persisted_title(monkeypatch, separate_writer):
    from media_cli.app import history_menu_controller, search
    from media_cli.app.history_menu_controller import HistoryMenuResult

    persist([entry('Old title')])
    assert len(storage.load_history()) == 1
    if separate_writer:
        persist([entry('New title'), entry('Old title')])
    else:
        show = dict(entry('New title')['show'], _episode_ids=[str(i) for i in range(1, 11)],
                    _episode_ids_ttype='sub')
        storage.save_history(show, '1', 'sub')
    monkeypatch.setattr(search.sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr(search.app_core, 'batch_prepare_shows_display_state', lambda *args: None)
    monkeypatch.setattr(search.app_core, '_poster_manager', SimpleNamespace())
    monkeypatch.setattr(search.history_domain, 'history_entry_should_auto_refresh', lambda *args, **kwargs: False)
    rows = []

    def inspect(*args, read_view, **kwargs):
        rows.extend(item.label_text for item in read_view().items)
        return HistoryMenuResult('back')

    monkeypatch.setattr(history_menu_controller, 'run_history_menu', inspect)
    assert search.handle_history_state(CliFlags(show_image=False), UiState(history_filter='Active'),
                                       MachineState(), {}, SimpleNamespace(), 'sub', None) == 'SEARCH'
    assert rows == ['New title', 'Old title']
