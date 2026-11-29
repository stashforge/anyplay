"""Network-free franchise grouping from explicit tracker identities and relations."""
from datetime import date

RELATIONS = frozenset({'PREQUEL', 'SEQUEL', 'PARENT', 'SIDE_STORY', 'SUMMARY', 'ALTERNATIVE'})


def _identity(namespace, value):
    if isinstance(value, bool):
        return None
    text = str(value or '')
    return (namespace, int(text)) if text.isdecimal() and int(text) > 0 else None


def _identities(show):
    return tuple(identity for identity in (
        _identity('anilist', show.get('aniListId') or show.get('_anilist_id')),
        _identity('mal', show.get('malId') or show.get('myanimelist_id')),
    ) if identity)


def release_date_key(show):
    """Only complete, valid dates participate; partial/unknown dates keep their slots."""
    value = show.get('airedStart') or show.get('startDate')
    if not isinstance(value, dict):
        return None
    try:
        return date(int(value['year']), int(value['month']), int(value.get('day') or value.get('date')))
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def group_franchise_results(shows):
    """Return original records grouped by first occurrence, without fetching or mutating.

    Broad OTHER/CHARACTER/ADAPTATION links are intentionally excluded. Provider IDs
    and names never establish tracker identity. Absent related nodes may connect
    returned titles, but are never added to the output.
    """
    shows = tuple(shows)
    parents = {}

    def root(key):
        parents.setdefault(key, key)
        while parents[key] != key:
            parents[key] = parents[parents[key]]
            key = parents[key]
        return key

    def connect(keys):
        if keys:
            first = root(keys[0])
            for key in keys[1:]:
                parents[root(key)] = first

    identities = [_identities(show) for show in shows]
    for show, keys in zip(shows, identities):
        connect(keys)
        if not keys:
            continue
        relations = show.get('relations')
        edges = relations.get('edges') if isinstance(relations, dict) else ()
        if not isinstance(edges, (list, tuple)):
            edges = ()
        for edge in edges:
            if not isinstance(edge, dict) or edge.get('relationType') not in RELATIONS:
                continue
            node = edge.get('node') or {}
            if not isinstance(node, dict) or node.get('type') != 'ANIME':
                continue
            related = tuple(key for key in (_identity('anilist', node.get('id')),
                                            _identity('mal', node.get('idMal'))) if key)
            connect(keys + related)
    groups = {}
    for index, (show, keys) in enumerate(zip(shows, identities)):
        key = root(keys[0]) if keys else ('unmatched', index)
        groups.setdefault(key, []).append(show)
    result = []
    for group in groups.values():
        dated = iter(sorted((show for show in group if release_date_key(show) is not None), key=release_date_key))
        result.extend(next(dated) if release_date_key(show) is not None else show for show in group)
    return tuple(result)
