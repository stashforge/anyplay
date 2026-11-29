import pytest

@pytest.fixture(autouse=True)
def isolated_franchise_cache(monkeypatch, tmp_path):
    monkeypatch.setattr('media_cli.state.paths.STATE_DIR', str(tmp_path))
    monkeypatch.setattr('media_cli.core.franchise_metadata.fetch_titles', lambda ids: [])

from media_cli.core import enrichment
from media_cli.services.normalize import normalize_media
from media_cli.domain.franchise import group_franchise_results


def complete(identity, **ids):
    return dict(_id=identity, _provider='anipm', name='Example', description='Description',
                genres=['Action'], **ids)


def test_complete_mal_only_results_are_batched_and_grouped(monkeypatch):
    a = complete('second', malId=20)
    other = complete('other')
    b = complete('first', myanimelist_id=10)
    calls = []
    def fetch(token, **kwargs):
        calls.append(kwargs)
        return [normalize_media({'id': 2, 'idMal': 20, 'title': {'romaji': 'Example'},
                    'startDate': {'year': 2020, 'month': 1, 'day': 1},
                    'relations': {'edges': [{'relationType': 'PREQUEL', 'node': {'id': 1, 'idMal': 10, 'type': 'ANIME'}}]}}),
                normalize_media({'id': 1, 'idMal': 10, 'title': {'romaji': 'Example'},
                    'startDate': {'year': 2019, 'month': 1, 'day': 1}, 'relations': {'edges': []}})]
    monkeypatch.setattr(enrichment, 'fetch_anilist_by_ids', fetch)
    monkeypatch.setattr(enrichment, 'save_source_anilist_matches', lambda rows: None)
    rows, pending = enrichment.enrich_provider_results_fast([a, other, b], include_relations=True)
    assert pending == [a, b]
    updates = []
    enrichment.enrich_provider_results_background(pending, on_updated_callback=lambda: updates.append(True), include_relations=True)
    assert calls == [{'anilist_ids': [], 'mal_ids': ['20', '10'], 'raise_errors': True}]
    assert updates == [True]
    assert group_franchise_results(rows) == (b, a, other)
    assert a['_id'] == 'second' and b['_id'] == 'first'
    enrichment.enrich_provider_results_background(pending, include_relations=True)
    assert len(calls) == 1


def test_background_deduplicates_ids_and_accepts_aliases(monkeypatch):
    rows = [complete('a', _anilist_id=1, malId=10), complete('b', aniListId=1),
            complete('c', malId=20), complete('d', myanimelist_id=20)]
    calls = []
    monkeypatch.setattr(enrichment, 'fetch_anilist_by_ids', lambda token, **kw: calls.append(kw) or [])
    enrichment.enrich_provider_results_background(rows, include_relations=True)
    assert calls == [{'anilist_ids': ['1'], 'mal_ids': ['20'], 'raise_errors': True}]


def test_existing_relationships_skip_fetch_and_unmapped_titles_stay_unchanged(monkeypatch):
    a = complete('a', malId=10, aniListId=1)
    a['relations'] = {'edges': []}
    b = complete('b')
    monkeypatch.setattr(enrichment, 'fetch_anilist_by_ids', lambda *a, **kw: (_ for _ in ()).throw(AssertionError('unexpected fetch')))
    assert enrichment.enrich_provider_results_fast([a, b], include_relations=True)[1] == []
    enrichment.enrich_provider_results_background([a, b], include_relations=True)


@pytest.mark.parametrize('cancel_stage', [None, 'provider', 'enrichment'])
def test_search_publishes_only_after_enrichment_and_sorting(monkeypatch, cancel_stage):
    from media_cli.app import search_coordinator as coordinator
    from media_cli.context import FLAGS
    import media_cli.app_core as app_core
    workers = []
    class DeferredThread:
        def __init__(self, target, **kwargs):
            self.target = target
        def start(self):
            workers.append(self.target)
        def join(self):
            self.target()
    a, b = complete('second', malId=20), complete('first', malId=10)
    monkeypatch.setattr(coordinator.threading, 'Thread', DeferredThread)
    monkeypatch.setattr(coordinator, '_provider_search_cache', {})
    monkeypatch.setattr(coordinator, 'load_config', lambda: {})
    def provider(*args, **kwargs):
        if cancel_stage == 'provider':
            live.cancel()
        return [a, b]
    monkeypatch.setattr(coordinator, 'search_anime', provider)
    monkeypatch.setattr(coordinator.sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr(FLAGS, 'plain_mode', False)
    monkeypatch.setattr(app_core, 'batch_prepare_shows_display_state', lambda *args: None)
    def enrich(*args, **kwargs):
        assert results() == [] and not live()[2]
        assert status().message == 'Enriching metadata…'
        if cancel_stage == 'enrichment':
            live.cancel()
        a.update(airedStart={'year': 2020, 'month': 1, 'date': 1},
                 relations={'edges': [{'relationType': 'PREQUEL', 'node': {'idMal': 10, 'type': 'ANIME'}}]})
        b.update(airedStart={'year': 2019, 'month': 1, 'date': 1})
    monkeypatch.setattr(enrichment, 'enrich_provider_results_background', enrich)
    live, results, status, error = coordinator.make_provider_oneshot_search('test', 'sub', 'anipm')
    assert results() == []
    workers[0]()
    if cancel_stage:
        assert results() == [] and coordinator._provider_search_cache == {}
    else:
        assert results() == [b, a] and live()[2] and not error()
