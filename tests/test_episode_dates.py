"""Provider dates survive catalogue normalization and title-object handoff."""
from copy import deepcopy
import json

import pytest

from media_cli.providers.animexin import AnimeXinProvider
from media_cli.providers.lucifer import LuciferDonghuaProvider
from media_cli.providers.animekhor import AnimeKhorProvider
from media_cli.providers.shared.wordpress import _episode_date_iso
from media_cli.providers.shared.schema import build_catalog
from media_cli.services.catalog import (update_available_count_from_episode_ids,
                                        PreparedEpisodeSelection, commit_episode_selection)


@pytest.mark.parametrize('provider_class', [AnimeXinProvider, LuciferDonghuaProvider, AnimeKhorProvider])
def test_wordpress_episode_dates_reach_title_objects_without_extra_requests(provider_class):
    requests = []
    provider = provider_class(fetch=lambda url: requests.append(url) or markup)
    base = provider.base_url
    markup = f'''<h1 class="entry-title">Example</h1><div class="eplister"><ul>
      <li><a href="{base}/example-episode-1/"><span class="epl-num">1</span></a><span class="epl-date">November 19, 2026</span></li>
      <li><a href="{base}/example-episode-2/"><span class="epl-num">2</span></a><time datetime="2026-11-20T00:30:00+08:00">Yesterday</time></li>
      <li><a href="{base}/example-episode-3/"><span class="epl-num">3</span></a><span class="epl-date">Unknown</span></li>
      <li><a href="{base}/example-episode-4/"><span class="epl-num">4</span></a></li>
    </ul></div>'''
    catalog = provider.episode_catalog(base + '/example/')
    assert len(requests) == 1
    ids = catalog['ids']
    before = {'_id': base + '/example/', '_provider': provider.id, 'name': 'Example'}
    prepared = deepcopy(before)
    update_available_count_from_episode_ids(prepared, 'sub', ids, catalog['detail'], catalog['labels'],
                                            catalog['episodes_map'], catalog['by_number'])
    target = deepcopy(before)
    commit_episode_selection(target, PreparedEpisodeSelection(prepared, tuple(ids), before, 'sub'))
    episodes = target['_episodes_map_by_ttype']['sub']
    first = episodes[ids[0]]
    assert first['date'] == 'November 19, 2026'
    assert first['date_kind'] == 'posted'
    assert first['date_iso'] == '2026-11-19'
    assert first['date_precision'] == 'day'
    second = episodes[ids[1]]
    assert second['date'] == 'Yesterday'
    # Preserve the provider's calendar day, without assuming the user's timezone.
    assert second['date_iso'] == '2026-11-20'
    assert episodes[ids[2]]['date'] == 'Unknown'
    assert 'date_iso' not in episodes[ids[2]]
    assert 'date' not in episodes[ids[3]]
    assert 'date_kind' not in episodes[ids[3]]
    assert target['_episodes_map'][ids[0]]['date_iso'] == '2026-11-19'
    prepared['_episodes_map'][ids[0]]['date_iso'] = 'changed'
    assert first['date_iso'] == '2026-11-19'
    json.dumps(target)


@pytest.mark.parametrize('raw,expected', [
    ('Nov 19, 2026', '2026-11-19'), ('2026-11-19', '2026-11-19'),
    ('2026-11-19T23:45:00Z', '2026-11-19'),
    ('Yesterday', None), ('03/04/2026', None), ('February 30, 2026', None), ('', None),
])
def test_date_parsing_never_guesses_relative_or_ambiguous_dates(raw, expected):
    assert _episode_date_iso(raw) == expected


def test_dates_survive_repeated_catalogue_normalization_and_translation_separation():
    first = build_catalog(episodes={
        'sub': [{'id': 'same', 'label': '1', 'date': '2026-11-19', 'date_kind': 'posted', 'date_iso': '2026-11-19'}],
        'dub': [{'id': 'same', 'label': '1', 'date': '2026-11-20', 'date_kind': 'released'}],
    })
    rebuilt = build_catalog(episodes=first['episodes'])
    assert rebuilt['episodes_map_by_ttype']['sub']['same']['date_iso'] == '2026-11-19'
    assert rebuilt['episodes_map_by_ttype']['dub']['same']['date'] == '2026-11-20'
    assert rebuilt['episodes_map_by_ttype']['dub']['same']['date_kind'] == 'released'
    assert 'date_iso' not in rebuilt['episodes_map_by_ttype']['dub']['same']
