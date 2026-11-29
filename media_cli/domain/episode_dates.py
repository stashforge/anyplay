"""Display provider dates and independently labelled release estimates."""
from datetime import date
import math


def needs_release_observations(show, ttype='sub'):
    from ..providers.shared.models import title_provider_key, title_provider_id
    from .metadata import resolved_media_status
    if title_provider_key(show) not in {'animexin', 'lucifer', 'animekhor'} or resolved_media_status(show) != 'AIRING':
        return False
    saved = show.get('_episode_release_observations') or {}
    return (saved.get('provider') != title_provider_key(show)
            or saved.get('title_id') != title_provider_id(show)
            or ttype not in (saved.get('by_ttype') or {}))


def cache_release_observations(show, ttype, episodes):
    """Keep a small provider/title/translation-scoped sample for saved History."""
    from copy import deepcopy
    from ..providers.shared.models import title_provider_id, title_provider_key
    provider, identity = title_provider_key(show), title_provider_id(show)
    saved = show.get('_episode_release_observations') or {}
    if saved.get('provider') == provider and saved.get('title_id') == identity:
        sample = deepcopy(saved)
    else:
        sample = {'provider': provider, 'title_id': identity, 'by_ttype': {}}
    def number(entry):
        try:
            value = float(entry.get('absolute_number') or entry.get('franchise_number') or entry.get('number') or 0)
            return value if math.isfinite(value) else 0
        except (ValueError, TypeError):
            return 0
    ordered = sorted((entry for entry in episodes.values() if entry.get('kind', 'episode') == 'episode'), key=number)[-16:]
    keys = ('id', 'number', 'absolute_number', 'franchise_number', 'kind',
            'translation_type', 'date', 'date_iso', 'date_kind', 'date_precision')
    sample['by_ttype'][ttype] = [{key: deepcopy(entry[key]) for key in keys if key in entry} for entry in ordered]
    if saved == sample:
        return False
    show['_episode_release_observations'] = sample
    import logging
    logging.getLogger(__name__).debug('Release observations collected: provider=%s translation=%s samples=%d dated=%d',
        provider, ttype, len(ordered), sum(bool(entry.get('date_iso')) for entry in ordered))
    return True


def _saved_episode_map(show, ttype):
    from ..providers.shared.models import title_provider_id, title_provider_key
    saved = show.get('_episode_release_observations') or {}
    if saved.get('provider') != title_provider_key(show) or saved.get('title_id') != title_provider_id(show):
        return {}
    return {str(index): entry for index, entry in enumerate((saved.get('by_ttype') or {}).get(ttype) or ())}


def episode_map(show, ttype='sub'):
    by_type = show.get('_episodes_map_by_ttype')
    if isinstance(by_type, dict) and ttype in by_type:
        return by_type[ttype] or {}
    if '_episodes_map' in show and show.get('_episode_ids_ttype') in (None, ttype):
        return {key: value for key, value in (show.get('_episodes_map') or {}).items()
                if value.get('translation_type', ttype) == ttype}
    return _saved_episode_map(show, ttype)


def episode_date_text(episode, *, latest=False, today=None):
    if not episode:
        return ''
    value = str(episode.get('date') or '').strip()
    iso = episode.get('date_iso')
    day = None
    if iso:
        try:
            day = date.fromisoformat(iso)
            months = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')
            value = f'{day.day} {months[day.month - 1]} {day.year}'
        except (ValueError, TypeError):
            pass
    if not value or value.casefold() in {'unknown', 'n/a', 'none', '-'}:
        return ''
    kind = {'posted': 'Posted', 'aired': 'Aired', 'released': 'Released'}.get(episode.get('date_kind'), 'Date')
    if latest:
        if day is not None:
            today = today or date.today()
            age = (today - day).days
            if age < 0:
                return ''
            if age == 0:
                value = 'today'
            elif age == 1:
                value = 'yesterday'
            elif age < 7:
                value = f'{age}d ago'
            elif day.year == today.year:
                value = f'{day.day} {months[day.month - 1]}'
        return f'Last release {value}'
    return f'{kind} {value}'


def latest_episode_date(show, ttype='sub', *, today=None):
    from .metadata import resolved_media_status
    if resolved_media_status(show) != 'AIRING':
        return ''
    entries = [entry for entry in episode_map(show, ttype).values()
               if entry.get('kind', 'episode') == 'episode']
    def number(entry):
        try:
            value = float(entry.get('absolute_number') or entry.get('franchise_number') or entry.get('number') or 0)
            return value if math.isfinite(value) else 0
        except (ValueError, TypeError):
            return 0
    # Do not substitute an older dated episode when the latest has no date.
    return episode_date_text(max(entries, key=number), latest=True, today=today) if entries else ''


def episode_release_context(show, ttype='sub'):
    from .release_prediction import next_release_text
    return tuple(value for value in (latest_episode_date(show, ttype), next_release_text(show, ttype)) if value)


def with_latest_episode_date(context, show, ttype='sub'):
    return ' · '.join(part for part in (context, *episode_release_context(show, ttype)) if part)
