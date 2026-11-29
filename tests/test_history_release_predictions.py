"""History can estimate from saved bounded observations without opening titles."""
from copy import deepcopy
from datetime import date, timedelta
import json
from types import SimpleNamespace

from media_cli.core.storage import sanitize_show_for_history
from media_cli.domain.episode_dates import cache_release_observations
from media_cli.domain.release_prediction import predict_next_release
from media_cli.providers.shared.schema import build_catalog
from media_cli.services.catalog import update_available_count_from_episode_ids


def catalog(days):
    return build_catalog(episodes={'sub': [{'id': str(i), 'label': str(i), 'date': day,
                                          'date_iso': day, 'date_kind': 'posted'}
                                         for i, day in enumerate(days, 1)]})


def show():
    return {'_id': 'example', '_provider': 'animexin', 'name': 'Example', 'type': 'ONA',
            'status': 'RELEASING', 'description': 'Saved', 'genres': ['Action'], '_local_progress': 0}


def attach(target, value):
    update_available_count_from_episode_ids(target, 'sub', value['ids'], value['detail'], value['labels'],
                                           value['episodes_map'], value['by_number'])


def test_history_json_keeps_estimate_without_full_catalogue():
    target = show()
    attach(target, catalog(['2026-11-12', '2026-11-13', '2026-11-19', '2026-11-20']))
    saved = json.loads(json.dumps(sanitize_show_for_history(target)))
    assert '_episodes_map' not in saved and '_episode_ids' not in saved
    prediction = predict_next_release(saved, today=date(2026, 11, 20))
    assert prediction.day == date(2026, 11, 26)
    assert prediction.confidence == 'observed'
    # Changing provider identity cannot reuse another provider's saved schedule.
    saved['_provider'] = 'lucifer'
    assert predict_next_release(saved, today=date(2026, 11, 20)) is None


def test_saved_observations_are_bounded_and_include_missing_latest_date():
    target = show()
    days = [(date(2026, 1, 1) + timedelta(days=7*i)).isoformat() for i in range(100)]
    attach(target, catalog(days))
    saved = sanitize_show_for_history(target)
    assert len(saved['_episode_release_observations']['by_ttype']['sub']) == 16
    target['_episodes_map']['100'].pop('date_iso')
    saved = sanitize_show_for_history(target)
    assert predict_next_release(saved, today=date(2028, 1, 1)) is None


def test_successful_same_count_refresh_updates_dates_and_failed_refresh_retains_them(monkeypatch):
    from media_cli.domain import history
    target = show()
    original = catalog(['2026-11-12', '2026-11-13', '2026-11-19', '2026-11-20'])
    attach(target, original)
    entry = {'show': sanitize_show_for_history(target), 'episode': '3', 'translation_type': 'sub', 'timestamp': 123}
    value = catalog(['2026-11-12', '2026-11-13', '2026-11-19', '2026-11-21'])
    provider = SimpleNamespace(get_title=lambda _: None, episode_catalog=lambda *a, **kw: value)
    monkeypatch.setattr('media_cli.services.catalog._provider_for_title', lambda _: provider)
    assert history._refresh_history_entry_provider_catalog(entry, enrich=False)
    cached = entry['show']['_episode_release_observations']['by_ttype']['sub']
    assert cached[-1]['date_iso'] == '2026-11-21'
    assert entry['timestamp'] == 123 and entry['episode'] == '3'
    before = deepcopy(entry['show']['_episode_release_observations'])
    value = {'state': 'unavailable', 'error': 'offline'}
    history._refresh_history_entry_provider_catalog(entry, enrich=False)
    assert entry['show']['_episode_release_observations'] == before


def test_empty_loaded_catalogue_clears_old_estimate_for_that_translation():
    target = show()
    attach(target, catalog(['2026-11-12', '2026-11-19']))
    attach(target, catalog([]))
    assert predict_next_release(sanitize_show_for_history(target)) is None


def test_saved_translation_samples_do_not_mix():
    target = show()
    cache_release_observations(target, 'sub', {'1': {'number': 1, 'date_iso': '2026-11-12'}, '2': {'number': 2, 'date_iso': '2026-11-19'}})
    cache_release_observations(target, 'dub', {})
    assert predict_next_release(target, 'sub', today=date(2026, 11, 19)) is not None
    assert predict_next_release(target, 'dub', today=date(2026, 11, 19)) is None


def test_history_header_renders_estimate_from_saved_data_without_provider_fetch(monkeypatch):
    from media_cli.app.history_menu_view import build_history_items
    from unittest.mock import patch
    target = show()
    attach(target, catalog(['2026-11-12', '2026-11-13', '2026-11-19', '2026-11-20']))
    saved = json.loads(json.dumps(sanitize_show_for_history(target)))
    saved['_local_progress'] = 0  # History's prepared display state.
    monkeypatch.setattr('media_cli.services.catalog.get_provider', lambda *a, **kw: (_ for _ in ()).throw(AssertionError('History rendering fetched a provider')))
    with patch('media_cli.domain.release_prediction.date') as clock:
        clock.today.return_value = date(2026, 11, 20)
        clock.fromisoformat.side_effect = date.fromisoformat
        rows = build_history_items([{'show': saved, 'episode': '0', 'translation_type': 'sub'}], show_cover=False)
    assert 'Next expected Thu, 26 Nov' in rows[0].footer_context


def test_history_refresh_patch_persists_release_sample_without_replacing_progress(monkeypatch):
    from media_cli.core import storage
    entry = {'show': show(), 'episode': '3', 'progress': 3, 'timestamp': 123, 'translation_type': 'sub'}
    monkeypatch.setattr(storage, 'load_history', lambda: [entry])
    writes = []
    monkeypatch.setattr(storage, 'save_refreshed_history', lambda values: writes.append(deepcopy(values)) or True)
    update = deepcopy(entry)
    attach(update['show'], catalog(['2026-11-12', '2026-11-13', '2026-11-19', '2026-11-20']))
    update.update(episode='1', progress=1, timestamp=1)
    assert storage.patch_history_entries_state([update])
    saved = sanitize_show_for_history(writes[-1][0]['show'])
    assert predict_next_release(saved, today=date(2026, 11, 20)).day == date(2026, 11, 26)
    assert (entry['episode'], entry['progress'], entry['timestamp']) == ('3', 3, 123)


def test_accepted_async_details_save_only_release_observations(monkeypatch):
    from media_cli.app.details_preparation import PreparedDetails, commit_details_transition
    from media_cli.core import storage
    original = show()
    prepared = deepcopy(original)
    attach(prepared, catalog(['2026-11-12', '2026-11-19']))
    calls = []
    monkeypatch.setattr(storage, 'is_incognito', lambda: False)
    monkeypatch.setattr(storage, 'patch_history_entry_show', lambda *args, **kwargs: calls.append((args, kwargs)))
    live = deepcopy(original)
    commit_details_transition(live, PreparedDetails(prepared, ('1', '2'), original))
    assert len(calls) == 1
    assert calls[0][1]['fields'] == ('_episode_release_observations',)
    assert live['_episode_release_observations']['by_ttype']['sub'][-1]['date_iso'] == '2026-11-19'
    assert 'timestamp' not in live


def test_missing_release_sample_detection_keeps_normal_refresh_cooldown():
    from media_cli.domain.episode_dates import needs_release_observations
    from media_cli.domain.history import history_entry_refresh_is_stale
    target = show()
    target['_provider_catalog_checked_at'] = 1000
    assert needs_release_observations(target)
    assert not history_entry_refresh_is_stale({'show': target}, now=1001, cooldown=3600)
    attach(target, catalog([]))
    assert not needs_release_observations(target)
