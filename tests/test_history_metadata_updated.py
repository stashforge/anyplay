from media_cli.domain import history


def test_metadata_time_advances_only_when_title_data_changes(monkeypatch):
    entry = {'show': {'name': 'Example', 'status': 'RELEASING', '_metadata_updated_at': 80}, 'timestamp': 50}
    monkeypatch.setattr(history.time, 'time', lambda: 100)
    def unchanged(entry, **kwargs):
        entry['show'].update(_provider_catalog_checked_at=100, _local_progress=3)
        return True
    monkeypatch.setattr(history, '_refresh_history_entry_provider_catalog_impl', unchanged)
    history._refresh_history_entry_provider_catalog(entry)
    assert entry['show']['_metadata_updated_at'] == 80
    def changed(entry, **kwargs):
        entry['show']['availableEpisodes'] = {'sub': 4}
        return True
    monkeypatch.setattr(history, '_refresh_history_entry_provider_catalog_impl', changed)
    history._refresh_history_entry_provider_catalog(entry)
    assert entry['show']['_metadata_updated_at'] == 100
    assert entry['timestamp'] == 50


def test_old_viewing_time_is_not_used_as_metadata_time(monkeypatch):
    entry = {'show': {'name': 'Example'}, 'timestamp': 50}
    monkeypatch.setattr(history, '_refresh_history_entry_provider_catalog_impl', lambda *a, **kw: False)
    assert history._refresh_history_entry_provider_catalog(entry) is False
    assert '_metadata_updated_at' not in entry['show']


def test_direct_metadata_patch_records_changes_without_touching_activity(monkeypatch):
    from media_cli.core import storage
    entry = {'show': {'_id': 'one', '_provider': 'animexin', 'name': 'Example',
                       'status': 'RELEASING', '_metadata_updated_at': 80},
             'timestamp': 50, 'translation_type': 'sub'}
    monkeypatch.setattr(storage, 'load_history', lambda: [entry])
    monkeypatch.setattr(storage, 'save_refreshed_history', lambda entries: True)
    monkeypatch.setattr(storage.time, 'time', lambda: 100)
    assert storage.patch_history_entry_show('one', 'sub', {
        '_id': 'one', '_provider': 'animexin', 'genres': ['Action']})
    assert entry['show']['_metadata_updated_at'] == 100
    assert entry['timestamp'] == 50
    monkeypatch.setattr(storage.time, 'time', lambda: 200)
    assert not storage.patch_history_entry_show('one', 'sub', {
        '_id': 'one', '_provider': 'animexin', 'genres': ['Action']})
    assert entry['show']['_metadata_updated_at'] == 100


def test_enrichment_preferred_title_is_an_allowed_history_field(monkeypatch):
    from media_cli.core import storage
    entry = {'show': {'_id': 'one', '_provider': 'animexin', 'name': 'Example'}, 'translation_type': 'sub', 'timestamp': 50}
    monkeypatch.setattr(storage, 'load_history', lambda: [entry])
    monkeypatch.setattr(storage, 'save_refreshed_history', lambda entries: True)
    assert storage.patch_history_entry_show('one', None, {'_id': 'one', '_provider': 'animexin',
                                                        'preferredAltName': 'Alternative'}, fields=('preferredAltName',))
    assert entry['show']['preferredAltName'] == 'Alternative'
    assert entry['timestamp'] == 50
