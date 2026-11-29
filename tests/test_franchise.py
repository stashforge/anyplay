from copy import deepcopy

from media_cli.domain.franchise import group_franchise_results
from media_cli.services.normalize import normalize_media, apply_media_update


def show(identity, year=None, edges=(), **kwargs):
    return dict(_id=f'provider-{identity}', aniListId=identity, name='Similar title',
                airedStart={'year': year, 'month': 1, 'date': 1} if year else None,
                relations={'edges': list(edges)}, **kwargs)


def edge(identity, relation='SEQUEL', kind='ANIME'):
    return {'relationType': relation, 'node': {'id': identity, 'type': kind}}


def test_groups_first_occurrence_and_sorts_dates_without_mutation():
    a2 = show(2, 2020, [edge(1, 'PREQUEL')])
    b2 = show(4, 2010, [edge(3, 'PREQUEL')])
    a1, b1 = show(1, 2019), show(3, 2009)
    rows = [a2, b2, a1, b1]
    original = deepcopy(rows)
    result = group_franchise_results(rows)
    assert result == (a1, a2, b1, b2)
    assert rows == original
    assert result[0] is a1


def test_names_genres_provider_ids_and_broad_relations_do_not_group():
    for relation, kind in [('OTHER', 'ANIME'), ('CHARACTER', 'ANIME'), ('ADAPTATION', 'MANGA')]:
        rows = [show(1, 2020, [edge(2, relation, kind)]), show(9), show(2, 2019)]
        assert group_franchise_results(rows) == tuple(rows)
    rows = [{'_id': 1, 'name': 'Same', 'genres': ['Magic']}, {'_id': 1, 'name': 'Same'}]
    assert group_franchise_results(rows) == tuple(rows)


def test_shared_absent_relation_connects_without_adding_titles():
    a, b, other = show(1, 2020, [edge(50)]), show(2, 2019, [edge(50)]), show(9)
    assert group_franchise_results([a, other, b]) == (b, a, other)


def test_unknown_dates_keep_slots_and_ties_keep_original_order():
    a = show(1, 2020, [edge(2), edge(3), edge(4)])
    unknown, earlier, tie = show(2), show(3, 2019), show(4, 2020)
    assert group_franchise_results([a, unknown, earlier, tie]) == (earlier, unknown, a, tie)


def test_tracker_namespaces_remain_distinct():
    rows = [show(1, 2020), {'_id': 'p', 'malId': 1, 'airedStart': {'year': 2019, 'month': 1, 'date': 1}}]
    assert group_franchise_results(rows) == tuple(rows)


def test_normalization_and_update_preserve_explicit_relationships():
    media = {'id': 1, 'relations': {'edges': [edge(2)]}}
    normalized = normalize_media(media)
    assert normalized['aniListId'] == '1'
    assert normalized['relations'] == media['relations']
    target = {"name": "Provider title"}
    apply_media_update(target, media)
    assert target['relations'] == media['relations']


def test_search_view_groups_without_replacing_provider_records():
    from media_cli.app.search_results_view import build_search_results_view
    a, other, b = show(1, 2020, [edge(2)]), show(9), show(2, 2019)
    view = build_search_results_view([a, other, b], provider_id='anipm', provider_name='AniPM',
                                    query='title', ttype='sub', prompt='Search')
    assert [item.reference for item in view.items] == [b, a, other]
    assert [item.id for item in view.items] == ['anipm:provider-2', 'anipm:provider-1', 'anipm:provider-9']


def test_enrichment_transfers_relations_but_preserves_provider_identity():
    from media_cli.core.enrichment import _merge_anilist_into_provider
    source = normalize_media({'id': 1, 'relations': {'edges': [edge(2)]}})
    target = {'_id': 'provider-title', 'name': 'Provider title'}
    _merge_anilist_into_provider(target, source)
    assert target['_id'] == 'provider-title'
    assert target['aniListId'] == '1'
    assert target['relations'] == source['relations']


def test_anilist_worker_publishes_ordered_labels_with_one_existing_lookup(monkeypatch):
    from media_cli.app import search_coordinator as coordinator
    import media_cli.app_core as app_core
    a, other, b = show(1, 2020, [edge(2)]), show(9), show(2, 2019)
    calls = []
    def search(*args, **kwargs):
        calls.append((args, kwargs))
        return [a, other, b]
    class InlineThread:
        def __init__(self, target, **kwargs):
            self.target = target
        def start(self):
            self.target()
    monkeypatch.setattr(coordinator, 'search_anilist', search)
    monkeypatch.setattr(coordinator.threading, 'Thread', InlineThread)
    monkeypatch.setattr(app_core, 'batch_prepare_shows_display_state', lambda *args: None)
    live, results, loading, error = coordinator.make_anilist_oneshot_search('', 'test')
    assert results() == [b, a, other]
    assert live()[2] is True and len(live()[0]) == 3
    assert len(calls) == 1 and not error()


def test_malformed_or_missing_relationship_data_is_ignored():
    for relations in (None, [], {'edges': None}, {'edges': True}, {'edges': [None, {'relationType': 'SEQUEL', 'node': []}]}):
        a = show(1, 2020)
        a['relations'] = relations
        b = show(2, 2019)
        assert group_franchise_results([a, b]) == (a, b)
