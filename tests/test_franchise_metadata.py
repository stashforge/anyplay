import json
from threading import Barrier

import pytest

from media_cli.core import franchise_metadata as metadata
from media_cli.core import enrichment
from media_cli.services.tenrai import normalize_title, fetch_titles


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr('media_cli.state.paths.STATE_DIR', str(tmp_path))
    monkeypatch.setattr('media_cli.context.FLAGS.incognito_mode', False)
    monkeypatch.setattr(enrichment, 'save_source_anilist_matches', lambda rows: None)


def test_parallel_lookup_disk_reuse_and_no_tracking_cache(monkeypatch, tmp_path):
    barrier = Barrier(2)
    calls = []
    def al(*args, **kwargs):
        calls.append('al')
        barrier.wait(timeout=2)
        return [{'_id': '1', 'malId': 10, 'name': 'Anime', '_anilist_progress': 9, 'relations': {'edges': []}}]
    def mal(ids):
        calls.append('mal')
        barrier.wait(timeout=2)
        return [{'malId': 10, 'name': 'MAL anime', 'relations': {'edges': []}}]
    monkeypatch.setattr(metadata, 'fetch_titles', mal)
    first = metadata.fetch_parallel_metadata(['1'], [], ['10'], '', al)
    assert len(first[0]) == len(first[1]) == 1
    assert sorted(calls) == ['al', 'mal']
    def forbidden(*args, **kwargs):
        pytest.fail('Cached request accessed network')
    monkeypatch.setattr(metadata, 'fetch_titles', forbidden)
    assert metadata.fetch_parallel_metadata(['1'], [], ['10'], '', forbidden) == first
    text = (tmp_path / 'cache/franchise-metadata.json').read_text()
    assert '_anilist_progress' not in text


def test_source_failure_does_not_hide_other_source_or_cache_failure(monkeypatch):
    def failure(*args, **kwargs):
        raise OSError('unavailable')
    monkeypatch.setattr(metadata, 'fetch_titles', lambda ids: [{'malId': 10}])
    a, m = metadata.fetch_parallel_metadata(['1'], [], ['10'], '', failure)
    assert a == [] and m == [{'malId': 10}]
    from media_cli.core.storage import franchise_metadata_cache
    assert 'v2:anilist:al:1' not in franchise_metadata_cache()


def test_expiry_negative_cache_and_incognito(monkeypatch, tmp_path):
    clock = [1000]
    monkeypatch.setattr(metadata.time, 'time', lambda: clock[0])
    calls = []
    def al(*args, **kwargs):
        calls.append(True)
        return []
    metadata.fetch_parallel_metadata(['1'], [], [], '', al)
    metadata.fetch_parallel_metadata(['1'], [], [], '', al)
    assert len(calls) == 1
    clock[0] += 901
    metadata.fetch_parallel_metadata(['1'], [], [], '', al)
    assert len(calls) == 2
    before = (tmp_path / 'cache/franchise-metadata.json').read_bytes()
    monkeypatch.setattr('media_cli.context.FLAGS.incognito_mode', True)
    metadata.fetch_parallel_metadata(['2'], [], [], '', al)
    assert (tmp_path / 'cache/franchise-metadata.json').read_bytes() == before


def test_tenrai_normalizes_full_story_to_shared_relationship():
    row = normalize_title({'mal_id': 39607, 'title': 'Recap',
        'aired': {'prop': {'from': {'year': 2019, 'month': 3, 'day': 26}}},
        'relations': [{'relation': 'Full Story', 'entry': [{'mal_id': 37430, 'type': 'anime'}]},
                      {'relation': 'Other', 'entry': [{'mal_id': 7, 'type': 'anime'}]}]})
    assert row['airedStart'] == {'year': 2019, 'month': 3, 'date': 26}
    assert row['relations']['edges'] == [{'relationType': 'PARENT', 'node': {'idMal': 37430, 'type': 'ANIME'}}]
    assert 'aniListId' not in row


def test_tenrai_batches_25_and_reads_included(monkeypatch):
    urls = []
    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, limit):
            return json.dumps({'data': {'mal_id': len(urls)}, 'included': [{'mal_id': 3}], 'missing_ids': []}).encode()
    def open_(request, **kwargs):
        urls.append(request.full_url)
        return Response()
    monkeypatch.setattr('media_cli.services.tenrai.urlopen', open_)
    rows = fetch_titles(list(range(1, 28)) + [1])
    assert len(urls) == 2
    assert urls[0].endswith('/1/full?ids=' + ','.join(map(str, range(2, 26))))
    assert urls[1].endswith('/26/full?ids=27')
    assert [row['malId'] for row in rows] == [1, 3]


def test_enrichment_prefers_anilist_and_fills_mal_only_without_fake_match(monkeypatch):
    al = {'_id': '1', 'malId': 10, 'relations': {'edges': []}, 'name': 'AniList title'}
    mal = {'malId': 20, 'relations': {'edges': [{'relationType': 'PARENT', 'node': {'idMal': 10, 'type': 'ANIME'}}]},
           'airedStart': {'year': 2019, 'month': 1, 'date': 1}}
    monkeypatch.setattr(metadata, 'fetch_parallel_metadata', lambda *args: ([al], [mal, {'malId': 10, 'name': 'Wrong'}]))
    rows = [{'_id': 'provider1', 'aniListId': 1, 'malId': 10, '_anilist_progress': 5},
            {'_id': 'provider2', 'malId': 20}]
    enrichment.enrich_provider_results_background(rows, include_relations=True)
    assert rows[0]['_display_name'] == 'AniList title'
    assert rows[0]['_anilist_progress'] == 5
    assert rows[1]['relations'] == mal['relations']
    assert 'anilistMatch' not in rows[1] and 'aniListId' not in rows[1]
    assert rows[1]['_id'] == 'provider2'


def test_abandoned_metadata_lookup_does_not_delay_interpreter_exit(tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    code = '''
import threading
from media_cli.core import franchise_metadata as metadata
started = threading.Event()
def blocked(*args, **kwargs):
    started.set()
    threading.Event().wait(60)
metadata.fetch_titles = blocked
metadata.franchise_metadata_cache = lambda *args: {}
threading.Thread(target=lambda: metadata.fetch_parallel_metadata(['1'], [], ['10'], '', blocked), daemon=True).start()
assert started.wait(1)
print('ABANDONED', flush=True)
'''
    result = subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).resolve().parents[1],
                            capture_output=True, text=True, timeout=3)
    assert result.returncode == 0, result.stderr
    assert 'ABANDONED' in result.stdout
