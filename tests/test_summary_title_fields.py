"""Summary languages come from named fields, never synonym classification."""
from copy import deepcopy

from media_cli.domain.titles import get_summary_titles, named_title_fields


def test_generic_name_and_english_looking_synonym_are_not_promoted():
    show = dict(name='Tales of Herding Gods', _display_name='Mu Shen Ji',
                altNames=['Tales of Herding Gods'])
    before = deepcopy(show)
    assert 'englishName' not in named_title_fields(show)
    assert get_summary_titles(show) == ('Mu Shen Ji', 'Tales of Herding Gods')
    assert show == before


def test_explicit_english_wins_over_provider_name_and_list_preference():
    show = dict(name='Mu Shen Ji', englishName='Unknown',
                _display_name='Mu Shen Ji', _display_english_name='Tales of Herding Gods')
    assert get_summary_titles(show) == ('Tales of Herding Gods', 'Mu Shen Ji')


def test_explicit_provider_aliases_are_normalized_without_guessing():
    from media_cli.providers.shared.models import normalize_title
    source = dict(_id='one', name='Provider title', title_english='English title', title_romaji='Romaji title')
    show = normalize_title(source, provider_id='example', provider_name='Example')
    assert get_summary_titles(show) == ('English title', 'Romaji title')
    assert source['name'] == show['name'] == 'Provider title'


def test_tracker_generic_name_does_not_create_a_language_alias():
    from media_cli.core.enrichment import _merge_anilist_into_provider
    show = {'name':'Provider title'}
    _merge_anilist_into_provider(show, {'_id':'1', 'name':'Unlabelled tracker title'})
    assert '_display_name' not in show
    assert get_summary_titles(show) == ('Provider title', '')


def test_tenrai_language_labels_are_used_but_default_title_is_not_english():
    from media_cli.services.tenrai import normalize_title
    show = normalize_title(dict(mal_id=59953,title='Mu Shen Ji',titles=[
        {'type':'Default','title':'Mu Shen Ji'},
        {'type':'English','title':'Tales of Herding Gods'}]))
    assert get_summary_titles(show) == ('Tales of Herding Gods', 'Mu Shen Ji')
    default = normalize_title(dict(mal_id=59953,title='Mu Shen Ji'))
    assert not default['englishName']


def test_parallel_mal_names_fill_anilist_gaps_without_extra_fetch(monkeypatch):
    from media_cli.core import enrichment
    monkeypatch.setattr('media_cli.core.franchise_metadata.fetch_parallel_metadata',
        lambda *args: ([dict(_id='185721',malId=59953,name='Mu Shen Ji',romajiName='Mu Shen Ji',
                            englishName='',description='Description',genres=['Action'])],
                      [dict(malId=59953,englishName='Tales of Herding Gods')]))
    monkeypatch.setattr(enrichment,'save_source_anilist_matches',lambda pairs: None)
    show = dict(_id='provider-title',_provider='animexin',name='Mu Shen Ji',aniListId='185721',malId=59953)
    enrichment.enrich_provider_results_background([show],include_relations=True)
    assert get_summary_titles(show) == ('Tales of Herding Gods', 'Mu Shen Ji')
    assert show['name'] == 'Mu Shen Ji' and show['aniListId'] == '185721'
