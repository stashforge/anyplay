"""Public MAL metadata batches, normalized for shared franchise grouping."""
import json
import re
from urllib.request import Request, urlopen

_RELATIONS = {'Prequel': 'PREQUEL', 'Sequel': 'SEQUEL', 'Parent Story': 'PARENT',
              'Full Story': 'PARENT', 'Side Story': 'SIDE_STORY', 'Spin-Off': 'SIDE_STORY',
              'Summary': 'SUMMARY', 'Alternative Version': 'ALTERNATIVE'}


def normalize_title(row):
    identity = row.get('mal_id')
    if isinstance(identity, bool) or not str(identity or '').isdecimal() or int(identity) <= 0:
        return None
    edges = []
    for relation in row.get('relations') or []:
        kind = _RELATIONS.get(relation.get('relation'))
        if not kind:
            continue
        for entry in relation.get('entry') or []:
            if entry.get('type') == 'anime' and str(entry.get('mal_id') or '').isdecimal():
                edges.append({'relationType': kind, 'node': {'idMal': entry['mal_id'], 'type': 'ANIME'}})
    labelled = {str(value.get('type') or '').casefold(): value.get('title')
                for value in row.get('titles') or [] if isinstance(value, dict)}
    start = ((row.get('aired') or {}).get('prop') or {}).get('from') or {}
    end = ((row.get('aired') or {}).get('prop') or {}).get('to') or {}
    duration = str(row.get('duration') or '')
    hours = re.search(r'(\d+)\s*hr', duration)
    minutes = re.search(r'(\d+)\s*min', duration)
    duration_minutes = (int(hours[1]) * 60 if hours else 0) + (int(minutes[1]) if minutes else 0)
    return {'durationMinutes': duration_minutes or None,
            'sourceMaterial': row.get('source'),
            'studios': [studio['name'] for studio in row.get('studios') or [] if studio.get('name')],
            'season': {'year': row.get('year'), 'quarter': str(row.get('season') or '').title()},
            'airedEnd': {'year': end.get('year'), 'month': end.get('month'), 'date': end.get('day')} if end.get('year') else None,
            'malId': int(identity), 'name': row.get('title') or '',
            'englishName': row.get('title_english') or labelled.get('english') or '',
            'nativeName': row.get('title_japanese') or labelled.get('japanese') or '',
            'altNames': list(row.get('title_synonyms') or []),
            'description': row.get('synopsis') or '', 'genres': [g['name'] for g in row.get('genres') or [] if g.get('name')],
            'type': row.get('type'), 'episodeCount': row.get('episodes'), 'score': row.get('score'),
            'airedStart': {'year': start.get('year'), 'month': start.get('month'), 'date': start.get('day')},
            'relations': {'edges': edges}}


def fetch_titles(ids):
    ids = list(dict.fromkeys(str(value) for value in ids if str(value).isdecimal() and int(value) > 0))
    results = []
    for offset in range(0, len(ids), 25):
        batch = ids[offset:offset + 25]
        url = f'https://api.tenrai.org/v1/anime/{batch[0]}/full'
        if len(batch) > 1:
            url += '?ids=' + ','.join(batch[1:])
        with urlopen(Request(url, headers={'User-Agent': 'anyplay', 'Accept': 'application/json'}), timeout=12) as response:
            body = response.read(8 * 1024 * 1024 + 1)
        if len(body) > 8 * 1024 * 1024:
            raise ValueError('Tenrai batch response is too large')
        payload = json.loads(body)
        if not isinstance(payload, dict) or not isinstance(payload.get('data'), dict):
            raise ValueError('Invalid Tenrai batch response')
        for raw in [payload['data']] + (payload.get('included') or []):
            row = normalize_title(raw)
            if row and str(row['malId']) in batch:
                results.append(row)
    return results
