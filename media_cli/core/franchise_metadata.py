"""Parallel, persistently cached public metadata lookups for provider search."""
from .workers import DaemonExecutor
import logging
import time

from .storage import franchise_metadata_cache
from ..services.tenrai import fetch_titles

_PUBLIC = frozenset({'_id', 'aniListId', 'malId', 'name', 'englishName', 'romajiName', 'nativeName',
                     'altNames', 'description', 'genres', 'episodeCount', 'type', 'format', 'score',
                     'thumbnail', 'airedStart', 'airedEnd', 'season', 'status', 'relations', 'durationMinutes', 'studios', 'sourceMaterial'})


def _key(source, namespace, identity):
    return f'v{3 if source == "tenrai" else 2}:{source}:{namespace}:{identity}'


def _cached(source, identities, fetch):
    if not identities:
        return []
    cache = franchise_metadata_cache()
    missing = [pair for pair in identities if _key(source, *pair) not in cache]
    if missing:
        rows = fetch(missing)  # Failures propagate: never cache a network error as not found.
        updates = {}
        for namespace, identity in missing:
            field = '_id' if namespace == 'al' else 'malId'
            row = next((row for row in rows if str(row.get(field)) == identity), None)
            public = {key: value for key, value in row.items() if key in _PUBLIC} if row else None
            updates[_key(source, namespace, identity)] = {
                'expires': time.time() + (86400 if public else 900), 'data': public}
        cache.update(franchise_metadata_cache(updates))
    unique = {}
    for namespace, identity in identities:
        row = (cache.get(_key(source, namespace, identity)) or {}).get('data')
        if isinstance(row, dict):
            unique[str(row.get('_id') or row.get('malId'))] = row
    return list(unique.values())


def fetch_parallel_metadata(al_ids, mal_ids, all_mal_ids, token, anilist_fetch):
    def anilist():
        identities = [('al', str(value)) for value in al_ids] + [('mal', str(value)) for value in mal_ids]
        def fetch(pairs):
            return anilist_fetch(token or '', anilist_ids=[v for ns, v in pairs if ns == 'al'],
                                 mal_ids=[v for ns, v in pairs if ns == 'mal'], raise_errors=True)
        return _cached('anilist', identities, fetch)

    def tenrai():
        identities = [('mal', str(value)) for value in all_mal_ids]
        return _cached('tenrai', identities, lambda pairs: fetch_titles([value for ns, value in pairs]))

    results = [[], []]
    with DaemonExecutor(max_workers=2, max_pending=2) as pool:
        futures = [pool.submit(anilist), pool.submit(tenrai)]
        for index, future in enumerate(futures):
            try:
                results[index] = future.result()
            except Exception as exc:
                logging.getLogger(__name__).debug('%s franchise lookup failed: %s', ('AniList', 'Tenrai')[index], exc)
    return tuple(results)
